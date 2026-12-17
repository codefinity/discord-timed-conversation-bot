"""Stores temporary channels and their muted speakers in SQLite (driven adapter for the ChannelRepository port)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

import aiosqlite

from bot.core.domain.temp_channel import Phase, TempChannel
from bot.core.ports.driven.channel_repository import ChannelRepository

SCHEMA_PATH = Path(__file__).with_name("dbscript.sql")

# Column order matches TempChannel's fields.
_CHANNEL_COLUMNS = "channel_id, guild_id, host_id, name, phase, deadline, duration_minutes, topic"

# Columns added to temp_channels after the first release, with their definitions.
# dbscript.sql creates them in a new database; open() adds them to an older one.
_ADDED_COLUMNS = {"topic": "TEXT"}


class SqliteChannelRepository(ChannelRepository):
    def __init__(self, connection: aiosqlite.Connection) -> None:
        self._db = connection

    @classmethod
    async def open(cls, path: Path | str) -> Self:
        """Open the database file, creating it and its tables if they don't exist."""
        connection = await aiosqlite.connect(path)
        try:
            await connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            await _add_missing_columns(connection)
        except BaseException:
            await connection.close()
            raise
        return cls(connection)

    async def close(self) -> None:
        await self._db.close()

    async def add(self, channel: TempChannel) -> None:
        # started_at is filled in by the database default.
        await self._db.execute(
            f"INSERT INTO temp_channels ({_CHANNEL_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                channel.channel_id,
                channel.guild_id,
                channel.host_id,
                channel.name,
                channel.phase.value,
                _write_time(channel.deadline),
                channel.duration_minutes,
                channel.topic,
            ),
        )
        await self._db.commit()

    async def advance(
        self,
        channel_id: int,
        *,
        from_phase: Phase,
        to_phase: Phase,
        deadline: datetime,
        duration_minutes: int | None = None,
        topic: str | None = None,
    ) -> bool:
        # One UPDATE checks and changes the phase, so of two racing callers
        # only one finds the channel still in from_phase.
        cursor = await self._db.execute(
            "UPDATE temp_channels"
            " SET phase = ?, deadline = ?,"
            " duration_minutes = COALESCE(?, duration_minutes), topic = COALESCE(?, topic)"
            " WHERE channel_id = ? AND phase = ? AND ended_at IS NULL",
            (
                to_phase.value,
                _write_time(deadline),
                duration_minutes,
                topic,
                channel_id,
                from_phase.value,
            ),
        )
        await self._db.commit()
        return cursor.rowcount == 1

    async def end(self, channel_id: int) -> None:
        # CURRENT_TIMESTAMP gives ended_at the same text format as started_at,
        # which the CHECK in dbscript.sql relies on to compare them.
        await self._db.execute(
            "UPDATE temp_channels SET ended_at = CURRENT_TIMESTAMP"
            " WHERE channel_id = ? AND ended_at IS NULL",
            (channel_id,),
        )
        # The channel's mutes end with it. Server mutes the bot still holds
        # stay in server_mutes until they are lifted.
        await self._db.execute("DELETE FROM muted_speakers WHERE channel_id = ?", (channel_id,))
        await self._db.commit()

    async def get_open(self, channel_id: int) -> TempChannel | None:
        async with self._db.execute(
            f"SELECT {_CHANNEL_COLUMNS} FROM temp_channels"
            " WHERE channel_id = ? AND ended_at IS NULL",
            (channel_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return _channel(row) if row is not None else None

    async def get_open_hosted_by(self, host_id: int) -> TempChannel | None:
        # Uses the partial unique index ix_temp_channels_open_host_id.
        async with self._db.execute(
            f"SELECT {_CHANNEL_COLUMNS} FROM temp_channels"
            " WHERE host_id = ? AND ended_at IS NULL",
            (host_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return _channel(row) if row is not None else None

    async def list_open(self) -> list[TempChannel]:
        async with self._db.execute(
            f"SELECT {_CHANNEL_COLUMNS} FROM temp_channels"
            " WHERE ended_at IS NULL ORDER BY started_at"
        ) as cursor:
            rows = await cursor.fetchall()
        return [_channel(row) for row in rows]


    # --- Features 7 to 9: muted speakers ------------------------------------------

    async def mute(self, channel_id: int, member_id: int) -> None:
        await self._db.execute(
            "INSERT INTO muted_speakers (channel_id, member_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
            (channel_id, member_id),
        )
        await self._db.commit()

    async def unmute(self, channel_id: int, member_id: int) -> None:
        await self._db.execute(
            "DELETE FROM muted_speakers WHERE channel_id = ? AND member_id = ?", (channel_id, member_id)
        )
        await self._db.commit()

    async def list_muted(self, channel_id: int) -> list[int]:
        async with self._db.execute(
            "SELECT member_id FROM muted_speakers WHERE channel_id = ? ORDER BY member_id", (channel_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [member_id for (member_id,) in rows]

    async def record_server_mute(self, guild_id: int, member_id: int) -> None:
        await self._db.execute(
            "INSERT INTO server_mutes (guild_id, member_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
            (guild_id, member_id),
        )
        await self._db.commit()

    async def forget_server_mute(self, guild_id: int, member_id: int) -> None:
        await self._db.execute(
            "DELETE FROM server_mutes WHERE guild_id = ? AND member_id = ?", (guild_id, member_id)
        )
        await self._db.commit()

    async def has_server_mute(self, guild_id: int, member_id: int) -> bool:
        async with self._db.execute(
            "SELECT 1 FROM server_mutes WHERE guild_id = ? AND member_id = ?", (guild_id, member_id)
        ) as cursor:
            return await cursor.fetchone() is not None

    async def list_server_mutes(self) -> list[tuple[int, int]]:
        async with self._db.execute(
            "SELECT guild_id, member_id FROM server_mutes ORDER BY guild_id, member_id"
        ) as cursor:
            rows = await cursor.fetchall()
        return [(guild_id, member_id) for guild_id, member_id in rows]


async def _add_missing_columns(connection: aiosqlite.Connection) -> None:
    """Add the columns of _ADDED_COLUMNS that a database from an older release lacks."""
    async with connection.execute("PRAGMA table_info(temp_channels)") as cursor:
        existing = {row[1] for row in await cursor.fetchall()}
    for column, definition in _ADDED_COLUMNS.items():
        if column not in existing:
            await connection.execute(f"ALTER TABLE temp_channels ADD COLUMN {column} {definition}")
    await connection.commit()


def _channel(row: Sequence[Any]) -> TempChannel:
    channel_id, guild_id, host_id, name, phase, deadline, duration_minutes, topic = row
    return TempChannel(
        channel_id=channel_id,
        guild_id=guild_id,
        host_id=host_id,
        name=name,
        phase=Phase(phase),
        deadline=datetime.fromisoformat(deadline),
        duration_minutes=duration_minutes,
        topic=topic,
    )


def _write_time(moment: datetime) -> str:
    """Write a moment as ISO 8601 text in UTC, always with microseconds, so every value has the same shape."""
    if moment.tzinfo is None:
        raise ValueError("deadlines must be timezone-aware")
    return moment.astimezone(UTC).isoformat(sep=" ", timespec="microseconds")
