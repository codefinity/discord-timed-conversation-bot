"""Fake driven ports, for testing use cases without Discord, a database or a real clock."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from bot.core.domain.errors import TryAgainLater
from bot.core.domain.temp_channel import SETUP_TIME_LIMIT, Phase, TempChannel
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.clock import Clock
from bot.core.ports.driven.voice_platform import VoiceConnection, VoicePlatform

GUILD_ID = 1
TRIGGER_ID = 10
OTHER_TRIGGER_ID = 11  # a second trigger channel, in another category
CHANNEL_ID = 600
HOST_ID = 100
GUEST_ID = 200
OTHER_GUEST_ID = 300
OTHER_CHANNEL_ID = 700  # a voice channel the bot did not create

NOW = datetime(2026, 12, 17, 18, 0, tzinfo=UTC)


class FakeClock(Clock):
    def __init__(self) -> None:
        self.current = NOW

    def now(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        self.current += timedelta(**kwargs)


class FakePlatform(VoicePlatform):
    """Discord as a few dictionaries: who is in which voice channel, and each channel's settings."""

    def __init__(self) -> None:
        self.voice: dict[int, int] = {}  # member ID -> voice channel ID
        self.channels: dict[int, dict] = {}  # settings of each channel that exists
        self.created: dict[int, dict] = {}  # settings each channel was created with
        self.deleted: list[int] = []
        self.renames: list[tuple[int, str]] = []
        self.statuses: list[tuple[int, str]] = []
        self.server_muted: set[int] = set()  # members server muted, by the bot or a moderator
        self.banned: dict[int, set[int]] = {}  # channel ID -> members who can't join it
        self.after_create: Callable[[], None] = lambda: None  # lets a test act while a channel is created
        self.create_error: Exception | None = None
        self.move_error: Exception | None = None
        self.delete_error: Exception | None = None
        self.mute_error: Exception | None = None
        self.rate_limited = False
        self._last_id = 500

    async def create_voice_channel(self, *, guild_id, name, user_limit, in_category_of):
        if self.create_error is not None:
            raise self.create_error
        self._last_id += 1
        settings = {
            "guild_id": guild_id,
            "name": name,
            "user_limit": user_limit,
            "in_category_of": in_category_of,
        }
        self.created[self._last_id] = dict(settings)
        self.channels[self._last_id] = settings
        self.after_create()
        return self._last_id

    async def delete_channel(self, channel_id):
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append(channel_id)
        self.channels.pop(channel_id, None)
        # Deleting a channel disconnects everyone in it.
        for member_id in [m for m, c in self.voice.items() if c == channel_id]:
            del self.voice[member_id]

    async def count_members(self, channel_id):
        if channel_id not in self.channels:
            return None
        return sum(1 for in_channel in self.voice.values() if in_channel == channel_id)

    async def is_member_in_channel(self, *, member_id, channel_id):
        return self.voice.get(member_id) == channel_id

    async def list_members(self, channel_id):
        return [member_id for member_id, in_channel in self.voice.items() if in_channel == channel_id]

    async def get_voice_connection(self, *, guild_id, member_id):
        if member_id not in self.voice:
            return None
        return VoiceConnection(channel_id=self.voice[member_id], server_muted=member_id in self.server_muted)

    async def set_server_mute(self, *, guild_id, member_id, muted):
        if self.mute_error is not None:
            raise self.mute_error
        if member_id not in self.voice:
            return False  # Discord can only mute members connected to voice.
        if muted:
            self.server_muted.add(member_id)
        else:
            self.server_muted.discard(member_id)
        return True

    async def ban_member(self, *, channel_id, member_id):
        self.banned.setdefault(channel_id, set()).add(member_id)

    async def disconnect_member(self, *, channel_id, member_id):
        if self.voice.get(member_id) == channel_id:
            del self.voice[member_id]

    def join(self, member_id: int, channel_id: int | None) -> None:
        """A member joins a voice channel, or with None leaves voice."""
        if channel_id is None:
            self.voice.pop(member_id, None)
        else:
            self.voice[member_id] = channel_id

    async def get_channel_name(self, channel_id):
        settings = self.channels.get(channel_id)
        return settings["name"] if settings is not None else None

    async def move_member(self, *, guild_id, member_id, channel_id):
        if self.move_error is not None:
            raise self.move_error
        if member_id not in self.voice:
            return False
        self.voice[member_id] = channel_id
        return True

    async def rename_channel(self, channel_id, name):
        if self.rate_limited:
            raise TryAgainLater(600.0)
        self.renames.append((channel_id, name))
        self.channels[channel_id]["name"] = name

    async def set_status(self, channel_id, status):
        if self.rate_limited:
            raise TryAgainLater(30.0)
        self.statuses.append((channel_id, status))
        self.channels[channel_id]["status"] = status


class FakeRepository(ChannelRepository):
    def __init__(self) -> None:
        self.channels: dict[int, TempChannel] = {}
        self.ended: list[int] = []
        self.muted: dict[int, list[int]] = {}  # channel ID -> members its host muted
        self.server_mutes: set[tuple[int, int]] = set()  # (guild ID, member ID) the bot muted
        self.add_error: Exception | None = None
        # Lets a test change a channel just before advance() checks its phase,
        # as another use case could while this one waits on the database.
        self.before_advance: Callable[[], None] = lambda: None

    @property
    def added(self) -> list[TempChannel]:
        return list(self.channels.values())

    async def add(self, channel):
        if self.add_error is not None:
            raise self.add_error
        self.channels[channel.channel_id] = channel

    async def advance(
        self, channel_id, *, from_phase, to_phase, deadline, duration_minutes=None, topic=None
    ):
        self.before_advance()
        channel = await self.get_open(channel_id)
        if channel is None or channel.phase is not from_phase:
            return False
        self.channels[channel_id] = replace(
            channel,
            phase=to_phase,
            deadline=deadline,
            duration_minutes=channel.duration_minutes if duration_minutes is None else duration_minutes,
            topic=channel.topic if topic is None else topic,
        )
        return True

    async def end(self, channel_id):
        if channel_id in self.channels and channel_id not in self.ended:
            self.ended.append(channel_id)
            self.muted.pop(channel_id, None)

    async def get_open(self, channel_id):
        if channel_id in self.ended:
            return None
        return self.channels.get(channel_id)

    async def get_open_hosted_by(self, host_id):
        open_channels = [c for c in await self.list_open() if c.host_id == host_id]
        assert len(open_channels) <= 1, "a member hosts at most one open channel"
        return open_channels[0] if open_channels else None

    async def list_open(self):
        return [c for c in self.channels.values() if c.channel_id not in self.ended]

    async def mute(self, channel_id, member_id):
        muted = self.muted.setdefault(channel_id, [])
        if member_id not in muted:
            muted.append(member_id)

    async def unmute(self, channel_id, member_id):
        if member_id in self.muted.get(channel_id, []):
            self.muted[channel_id].remove(member_id)

    async def list_muted(self, channel_id):
        if channel_id in self.ended:
            return []
        return list(self.muted.get(channel_id, []))

    async def record_server_mute(self, guild_id, member_id):
        self.server_mutes.add((guild_id, member_id))

    async def forget_server_mute(self, guild_id, member_id):
        self.server_mutes.discard((guild_id, member_id))

    async def has_server_mute(self, guild_id, member_id):
        return (guild_id, member_id) in self.server_mutes

    async def list_server_mutes(self):
        return sorted(self.server_mutes)

    def set_phase(self, channel_id: int, phase: Phase, deadline: datetime) -> None:
        self.channels[channel_id] = replace(self.channels[channel_id], phase=phase, deadline=deadline)


def open_channel(
    platform: FakePlatform,
    repository: FakeRepository,
    *,
    phase: Phase = Phase.SETUP,
    deadline: datetime = NOW + SETUP_TIME_LIMIT,
    channel_id: int = CHANNEL_ID,
    host_id: int = HOST_ID,
    members: tuple[int, ...] = (HOST_ID, GUEST_ID),
    topic: str | None = None,
    duration_minutes: int | None = None,
) -> TempChannel:
    """Set up an open temporary channel that exists in Discord, with members in it.

    A channel past SETUP has a topic, "Dune", and a length, 30 minutes, unless
    the test gives others.
    """
    if phase is not Phase.SETUP:
        topic = "Dune" if topic is None else topic
        duration_minutes = 30 if duration_minutes is None else duration_minutes
    channel = TempChannel(
        channel_id=channel_id,
        guild_id=GUILD_ID,
        host_id=host_id,
        name="Nikhil's Channel",
        phase=phase,
        deadline=deadline,
        duration_minutes=duration_minutes,
        topic=topic,
    )
    repository.channels[channel_id] = channel
    platform.channels[channel_id] = {"name": "Nikhil's Channel", "user_limit": 5}
    for member_id in members:
        platform.voice[member_id] = channel_id
    return channel
