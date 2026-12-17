"""Port for storing the temporary channels the bot creates, where each one's conversation is,
and whom its host has muted."""

from abc import ABC, abstractmethod
from datetime import datetime

from bot.core.domain.temp_channel import Phase, TempChannel


class ChannelRepository(ABC):
    @abstractmethod
    async def add(self, channel: TempChannel) -> None:
        """Save a newly created channel and record that it started now."""

    @abstractmethod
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
        """Move an open channel from one phase to the next, with a new deadline.

        Does nothing, and returns False, unless the channel is open and still
        in from_phase. Checking and changing the phase is a single step, so
        when two use cases race to move the same channel (the host taking the
        extra time just as the offer runs out), only one of them succeeds.
        duration_minutes and topic are saved only when they are given.
        """

    @abstractmethod
    async def end(self, channel_id: int) -> None:
        """Record that the channel ended now, and forget whom its host muted.

        Does nothing if it has already ended or is unknown.
        """

    @abstractmethod
    async def get_open(self, channel_id: int) -> TempChannel | None:
        """Return the channel if the bot created it and it has not ended, otherwise None."""

    @abstractmethod
    async def get_open_hosted_by(self, host_id: int) -> TempChannel | None:
        """Return the channel the member hosts that has not ended, or None.

        A member hosts at most one open channel at a time.
        """

    @abstractmethod
    async def list_open(self) -> list[TempChannel]:
        """Return every channel that has not ended."""

    # --- Features 7 to 9: muted speakers ------------------------------------------

    @abstractmethod
    async def mute(self, channel_id: int, member_id: int) -> None:
        """Record that the host muted the member in their channel. Does nothing if they already have."""

    @abstractmethod
    async def unmute(self, channel_id: int, member_id: int) -> None:
        """Record that the member is no longer muted in the channel. Does nothing if they weren't."""

    @abstractmethod
    async def list_muted(self, channel_id: int) -> list[int]:
        """Return the members the host has muted in the channel, while it is open."""

    @abstractmethod
    async def record_server_mute(self, guild_id: int, member_id: int) -> None:
        """Record that the bot server muted the member, so it lifts the mute later.

        A server mute applies across the whole server, so this is kept per
        member and server, not per channel.
        """

    @abstractmethod
    async def forget_server_mute(self, guild_id: int, member_id: int) -> None:
        """Record that the bot no longer holds a server mute on the member."""

    @abstractmethod
    async def has_server_mute(self, guild_id: int, member_id: int) -> bool:
        """Return whether the bot holds a server mute on the member."""

    @abstractmethod
    async def list_server_mutes(self) -> list[tuple[int, int]]:
        """Return every (guild_id, member_id) the bot holds a server mute on."""
