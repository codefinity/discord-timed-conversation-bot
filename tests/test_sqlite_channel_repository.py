"""The SQLite repository, against a real database file."""

import asyncio
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from bot.adapters.driven.sqlite.channel_repository import SqliteChannelRepository
from bot.core.domain.temp_channel import Phase, TempChannel

DEADLINE = datetime(2026, 12, 17, 18, 2, 0, 123456, tzinfo=UTC)
CHANNEL = TempChannel(
    channel_id=1234567890123456789,  # a realistic 19-digit Discord ID
    guild_id=1,
    host_id=2,
    name="Nikhil's Channel",
    phase=Phase.SETUP,
    deadline=DEADLINE,
)


def run(path, scenario):
    """Run scenario(repository) against the database file, and return its result."""

    async def main():
        repository = await SqliteChannelRepository.open(path)
        try:
            return await scenario(repository)
        finally:
            await repository.close()

    return asyncio.run(main())


def rows(path):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT phase, deadline, started_at, ended_at FROM temp_channels").fetchall()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "bot.db"


def test_a_saved_channel_reads_back_the_same(path):
    async def scenario(repository):
        await repository.add(CHANNEL)
        return await repository.get_open(CHANNEL.channel_id)

    assert run(path, scenario) == CHANNEL
    [(phase, deadline, started_at, ended_at)] = rows(path)
    assert (phase, deadline) == ("setup", "2026-12-17 18:02:00.123456+00:00")
    assert started_at is not None and ended_at is None


def test_deadlines_are_stored_in_utc(path):
    in_india = DEADLINE.astimezone(timezone(timedelta(hours=5, minutes=30)))

    async def scenario(repository):
        await repository.add(replace(CHANNEL, deadline=in_india))
        return await repository.get_open(CHANNEL.channel_id)

    assert run(path, scenario).deadline == DEADLINE
    assert rows(path)[0][1] == "2026-12-17 18:02:00.123456+00:00"


def test_advance_moves_the_channel_to_the_next_phase(path):
    later = DEADLINE + timedelta(minutes=30)

    async def scenario(repository):
        await repository.add(CHANNEL)
        moved = await repository.advance(
            CHANNEL.channel_id,
            from_phase=Phase.SETUP,
            to_phase=Phase.RUNNING,
            deadline=later,
            duration_minutes=30,
        )
        return moved, await repository.get_open(CHANNEL.channel_id)

    moved, channel = run(path, scenario)
    assert moved
    assert (channel.phase, channel.deadline, channel.duration_minutes) == (Phase.RUNNING, later, 30)


def test_advance_saves_the_topic(path):
    async def scenario(repository):
        await repository.add(CHANNEL)
        await repository.advance(
            CHANNEL.channel_id,
            from_phase=Phase.SETUP,
            to_phase=Phase.RUNNING,
            deadline=DEADLINE,
            duration_minutes=30,
            topic="Dune",
        )
        return await repository.get_open(CHANNEL.channel_id)

    assert run(path, scenario).topic == "Dune"


def test_advance_keeps_the_length_and_topic_when_none_are_given(path):
    async def scenario(repository):
        await repository.add(
            replace(CHANNEL, phase=Phase.RUNNING, duration_minutes=40, topic="Dune")
        )
        await repository.advance(
            CHANNEL.channel_id, from_phase=Phase.RUNNING, to_phase=Phase.TIME_UP, deadline=DEADLINE
        )
        return await repository.get_open(CHANNEL.channel_id)

    channel = run(path, scenario)
    assert (channel.duration_minutes, channel.topic) == (40, "Dune")


# temp_channels as the first release created it, before the topic column.
FIRST_RELEASE_SCHEMA = """
CREATE TABLE temp_channels (
    channel_id BIGINT NOT NULL PRIMARY KEY, guild_id BIGINT NOT NULL, host_id BIGINT NOT NULL,
    name TEXT NOT NULL, phase TEXT NOT NULL, deadline TIMESTAMP WITH TIME ZONE NOT NULL,
    duration_minutes INTEGER, started_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ended_at TIMESTAMP
);
INSERT INTO temp_channels (channel_id, guild_id, host_id, name, phase, deadline, duration_minutes)
VALUES (7, 1, 2, 'Old channel', 'running', '2026-12-17 18:02:00.123456+00:00', 30);
"""


def test_a_database_from_the_first_release_gets_the_topic_column(path):
    with sqlite3.connect(path) as db:
        db.executescript(FIRST_RELEASE_SCHEMA)

    async def scenario(repository):
        before = await repository.get_open(7)
        await repository.advance(
            7, from_phase=Phase.RUNNING, to_phase=Phase.TIME_UP, deadline=DEADLINE, topic="Dune"
        )
        return before, await repository.get_open(7)

    before, after = run(path, scenario)
    assert (before.name, before.duration_minutes, before.topic) == ("Old channel", 30, None)
    assert after.topic == "Dune"
    assert run(path, lambda repository: repository.list_open()) == [after]  # opening again is harmless


def test_advance_does_nothing_unless_the_channel_is_still_in_the_expected_phase(path):
    async def scenario(repository):
        await repository.add(replace(CHANNEL, phase=Phase.TIME_UP))
        first = await repository.advance(
            CHANNEL.channel_id, from_phase=Phase.TIME_UP, to_phase=Phase.EXTENDED, deadline=DEADLINE
        )
        # A second caller that also saw TIME_UP loses the race.
        second = await repository.advance(
            CHANNEL.channel_id, from_phase=Phase.TIME_UP, to_phase=Phase.CLOSING, deadline=DEADLINE
        )
        return first, second, await repository.get_open(CHANNEL.channel_id)

    first, second, channel = run(path, scenario)
    assert (first, second, channel.phase) == (True, False, Phase.EXTENDED)


def test_advance_does_nothing_to_an_ended_or_unknown_channel(path):
    async def scenario(repository):
        await repository.add(CHANNEL)
        await repository.end(CHANNEL.channel_id)
        ended = await repository.advance(
            CHANNEL.channel_id, from_phase=Phase.SETUP, to_phase=Phase.RUNNING, deadline=DEADLINE
        )
        unknown = await repository.advance(
            42, from_phase=Phase.SETUP, to_phase=Phase.RUNNING, deadline=DEADLINE
        )
        return ended, unknown

    assert run(path, scenario) == (False, False)


def test_end_records_the_end_once_and_closes_the_channel(path):
    async def scenario(repository):
        await repository.add(CHANNEL)
        await repository.end(CHANNEL.channel_id)
        first_end = rows(path)[0][3]
        await repository.end(CHANNEL.channel_id)
        return first_end, await repository.get_open(CHANNEL.channel_id)

    first_end, channel = run(path, scenario)
    assert first_end is not None and rows(path)[0][3] == first_end
    assert channel is None


def test_lists_open_channels_and_finds_the_one_a_member_hosts(path):
    other = replace(CHANNEL, channel_id=7, host_id=3, phase=Phase.RUNNING)
    ended = replace(CHANNEL, channel_id=8, host_id=4)

    async def scenario(repository):
        for channel in (CHANNEL, other, ended):
            await repository.add(channel)
        await repository.end(ended.channel_id)
        return (
            await repository.list_open(),
            await repository.get_open_hosted_by(3),
            await repository.get_open_hosted_by(4),
        )

    listed, hosted, none = run(path, scenario)
    assert sorted(c.channel_id for c in listed) == [7, CHANNEL.channel_id]
    assert hosted == other and none is None


def test_the_database_refuses_a_second_open_channel_for_one_host(path):
    async def scenario(repository):
        await repository.add(CHANNEL)
        await repository.add(replace(CHANNEL, channel_id=7))

    with pytest.raises(sqlite3.IntegrityError):
        run(path, scenario)


def test_opening_the_database_again_keeps_its_rows(path):
    async def add(repository):
        await repository.add(CHANNEL)

    async def read(repository):
        return await repository.list_open()

    run(path, add)
    assert run(path, read) == [CHANNEL]


# --- Features 7 to 9: muted speakers -------------------------------------------------


def test_records_whom_the_host_muted_until_they_unmute_them(path):
    async def scenario(repository):
        await repository.add(CHANNEL)
        await repository.mute(CHANNEL.channel_id, 30)
        await repository.mute(CHANNEL.channel_id, 20)
        await repository.mute(CHANNEL.channel_id, 30)  # again: harmless
        muted = await repository.list_muted(CHANNEL.channel_id)
        await repository.unmute(CHANNEL.channel_id, 30)
        await repository.unmute(CHANNEL.channel_id, 99)  # never muted: harmless
        return muted, await repository.list_muted(CHANNEL.channel_id)

    assert run(path, scenario) == ([20, 30], [20])


def test_a_channels_mutes_end_with_it_but_the_server_mutes_to_lift_stay(path):
    other = replace(CHANNEL, channel_id=CHANNEL.channel_id + 1, host_id=3)

    async def scenario(repository):
        await repository.add(CHANNEL)
        await repository.add(other)
        await repository.mute(CHANNEL.channel_id, 20)
        await repository.mute(other.channel_id, 20)
        await repository.record_server_mute(CHANNEL.guild_id, 20)
        await repository.end(CHANNEL.channel_id)
        return (
            await repository.list_muted(CHANNEL.channel_id),
            await repository.list_muted(other.channel_id),
            await repository.has_server_mute(CHANNEL.guild_id, 20),
        )

    assert run(path, scenario) == ([], [20], True)


def test_records_the_server_mutes_the_bot_must_lift(path):
    async def scenario(repository):
        await repository.record_server_mute(1, 20)
        await repository.record_server_mute(1, 20)  # again: harmless
        await repository.record_server_mute(2, 20)  # the same member in another server
        await repository.record_server_mute(1, 30)
        await repository.forget_server_mute(1, 30)
        await repository.forget_server_mute(1, 99)  # never recorded: harmless
        return (
            await repository.list_server_mutes(),
            await repository.has_server_mute(1, 20),
            await repository.has_server_mute(1, 30),
        )

    assert run(path, scenario) == ([(1, 20), (2, 20)], True, False)
    # Kept across restarts, since a mute may need lifting long after the channel ended.
    assert run(path, lambda repository: repository.list_server_mutes()) == [(1, 20), (2, 20)]


def test_a_database_from_an_earlier_release_gets_the_mute_tables(path):
    with sqlite3.connect(path) as db:
        db.executescript(FIRST_RELEASE_SCHEMA)

    async def scenario(repository):
        await repository.mute(7, 20)
        await repository.record_server_mute(1, 20)
        return await repository.list_muted(7), await repository.list_server_mutes()

    assert run(path, scenario) == ([20], [(1, 20)])
