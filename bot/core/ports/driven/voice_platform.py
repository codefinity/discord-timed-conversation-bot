"""Port for the changes the bot makes in Discord, and what it reads from there.

Any method that changes a channel may raise TryAgainLater when Discord is
limiting how often that change can be made.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class VoiceConnection:
    """Where a member is connected to voice."""

    channel_id: int
    server_muted: bool
    """Whether the member is server muted, by the bot or by a moderator."""


class VoicePlatform(ABC):
    @abstractmethod
    async def create_voice_channel(
        self,
        *,
        guild_id: int,
        name: str,
        user_limit: int,
        in_category_of: int,
    ) -> int:
        """Create a voice channel in the same category as another channel, and return its ID.

        Either the channel is created with all its settings, or nothing is left
        behind and an exception is raised. Raises TryAgainLater while Discord
        refuses to create more channels in the server, which can last hours.
        """

    @abstractmethod
    async def delete_channel(self, channel_id: int) -> None:
        """Delete a channel, which disconnects everyone in it. Does nothing if it no longer exists."""

    @abstractmethod
    async def count_members(self, channel_id: int) -> int | None:
        """Return how many members are in the voice channel, or None if it no longer exists."""

    @abstractmethod
    async def is_member_in_channel(self, *, member_id: int, channel_id: int) -> bool:
        """Return whether the member is connected to the voice channel right now."""

    @abstractmethod
    async def list_members(self, channel_id: int) -> list[int]:
        """Return the IDs of the members in the voice channel, or an empty list if it no longer exists."""

    @abstractmethod
    async def get_voice_connection(self, *, guild_id: int, member_id: int) -> VoiceConnection | None:
        """Return where the member is connected to voice in the server, or None if they aren't."""

    @abstractmethod
    async def get_channel_name(self, channel_id: int) -> str | None:
        """Return the voice channel's current name, or None if it no longer exists."""

    @abstractmethod
    async def move_member(self, *, guild_id: int, member_id: int, channel_id: int) -> bool:
        """Move a member into a voice channel.

        Return False if the member is no longer connected to voice, because
        Discord can only move members who are.
        """

    @abstractmethod
    async def rename_channel(self, channel_id: int, name: str) -> None:
        """Rename a channel. Discord allows two renames every 10 minutes."""

    @abstractmethod
    async def set_status(self, channel_id: int, status: str) -> None:
        """Set the channel's status, the text Discord shows under its name.

        Voice channels have no topic, so the status shows it, after the minutes that have passed.
        """

    @abstractmethod
    async def set_server_mute(self, *, guild_id: int, member_id: int, muted: bool) -> bool:
        """Server mute or unmute a member.

        A server mute takes effect at once, wherever the member is, and stays
        when they leave the channel: it applies across the whole server.
        Return False if the member is not connected to voice, because Discord
        can only change the mute of members who are.
        """

    @abstractmethod
    async def ban_member(self, *, channel_id: int, member_id: int) -> None:
        """Stop the member from joining the channel again. Does not disconnect them."""

    @abstractmethod
    async def disconnect_member(self, *, channel_id: int, member_id: int) -> None:
        """Disconnect the member from voice if they are in the channel. Otherwise do nothing."""
