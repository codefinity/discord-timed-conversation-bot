"""Makes the changes the core asks for in Discord (driven adapter for the VoicePlatform port)."""

from collections.abc import Awaitable

import discord

from bot.core.domain.errors import TryAgainLater
from bot.core.ports.driven.voice_platform import VoiceConnection, VoicePlatform

AUDIT_LOG_REASON = "Timed conversation channel"

# Discord's error code for moving, muting or disconnecting a member who is not connected to voice.
TARGET_NOT_CONNECTED_TO_VOICE = 40032


class DiscordVoicePlatform(VoicePlatform):
    def __init__(self, client: discord.Client) -> None:
        self._client = client

    async def create_voice_channel(
        self,
        *,
        guild_id: int,
        name: str,
        user_limit: int,
        in_category_of: int,
    ) -> int:
        guild = self._guild(guild_id)
        anchor = guild.get_channel(in_category_of)
        category = anchor.category if anchor is not None else None

        # discord.py creates channels with no permission overwrites, so a channel
        # in a private category would be visible to everyone. Copy the category's.
        # Discord limits how many channels a bot can create in a server over 24
        # hours, and can then refuse for hours.
        channel = await _within_rate_limit(
            guild.create_voice_channel(
                name,
                category=category,
                overwrites=category.overwrites if category is not None else {},
                user_limit=user_limit,
                reason=AUDIT_LOG_REASON,
            )
        )
        return channel.id

    async def delete_channel(self, channel_id: int) -> None:
        channel = self._client.get_channel(channel_id)
        if not isinstance(channel, discord.abc.GuildChannel):
            return
        try:
            await channel.delete(reason=AUDIT_LOG_REASON)
        except discord.NotFound:
            pass  # Already deleted.

    async def count_members(self, channel_id: int) -> int | None:
        channel = self._client.get_channel(channel_id)
        if not isinstance(channel, discord.VoiceChannel):
            return None
        return len(channel.voice_states)

    async def is_member_in_channel(self, *, member_id: int, channel_id: int) -> bool:
        channel = self._client.get_channel(channel_id)
        return isinstance(channel, discord.VoiceChannel) and member_id in channel.voice_states

    async def list_members(self, channel_id: int) -> list[int]:
        channel = self._client.get_channel(channel_id)
        if not isinstance(channel, discord.VoiceChannel):
            return []
        return list(channel.voice_states)

    async def get_voice_connection(self, *, guild_id: int, member_id: int) -> VoiceConnection | None:
        # Every member in a voice channel is in discord.py's cache, with their
        # voice state, so a member missing from it is not connected to voice.
        member = self._guild(guild_id).get_member(member_id)
        voice = member.voice if member is not None else None
        if voice is None or voice.channel is None:
            return None
        return VoiceConnection(channel_id=voice.channel.id, server_muted=voice.mute)

    async def get_channel_name(self, channel_id: int) -> str | None:
        channel = self._client.get_channel(channel_id)
        return channel.name if isinstance(channel, discord.VoiceChannel) else None

    async def move_member(self, *, guild_id: int, member_id: int, channel_id: int) -> bool:
        guild = self._guild(guild_id)
        channel = self._voice_channel(channel_id)

        # discord.py keeps every member who is in a voice channel in its cache,
        # so a member missing from it is not connected to voice.
        member = guild.get_member(member_id)
        if member is None:
            return False

        try:
            await member.move_to(channel, reason=AUDIT_LOG_REASON)
        except discord.HTTPException as error:
            if error.code == TARGET_NOT_CONNECTED_TO_VOICE:
                return False
            raise
        return True

    async def rename_channel(self, channel_id: int, name: str) -> None:
        channel = self._voice_channel(channel_id)
        await _within_rate_limit(channel.edit(name=name, reason=AUDIT_LOG_REASON))

    async def set_status(self, channel_id: int, status: str) -> None:
        channel = self._voice_channel(channel_id)
        # Discord shows the status under the channel's name. Editing only the
        # status sends only PUT /channels/{id}/voice-status, so it does not
        # count against the two renames Discord allows every 10 minutes.
        await _within_rate_limit(channel.edit(status=status, reason=AUDIT_LOG_REASON))

    async def set_server_mute(self, *, guild_id: int, member_id: int, muted: bool) -> bool:
        member = self._guild(guild_id).get_member(member_id)
        if member is None:
            return False  # Not connected to voice: see get_voice_connection.
        try:
            await _within_rate_limit(member.edit(mute=muted, reason=AUDIT_LOG_REASON))
        except discord.HTTPException as error:
            if error.code == TARGET_NOT_CONNECTED_TO_VOICE:
                return False
            raise
        return True

    async def ban_member(self, *, channel_id: int, member_id: int) -> None:
        channel = self._voice_channel(channel_id)
        # A member who has left voice is no longer in discord.py's cache.
        member = channel.guild.get_member(member_id)
        if member is None:
            try:
                member = await channel.guild.fetch_member(member_id)
            except discord.NotFound:
                return  # They have left the server.
        # Denying Connect stops them joining. It is kept with the member's
        # other permissions in the channel, and goes when the channel does.
        overwrite = channel.overwrites_for(member)
        overwrite.connect = False
        await _within_rate_limit(
            channel.set_permissions(member, overwrite=overwrite, reason=AUDIT_LOG_REASON)
        )

    async def disconnect_member(self, *, channel_id: int, member_id: int) -> None:
        channel = self._voice_channel(channel_id)
        member = channel.guild.get_member(member_id)
        voice = member.voice if member is not None else None
        if voice is None or voice.channel is None or voice.channel.id != channel_id:
            return  # Not in this channel: don't disconnect them from another.
        try:
            await member.move_to(None, reason=AUDIT_LOG_REASON)
        except discord.HTTPException as error:
            if error.code != TARGET_NOT_CONNECTED_TO_VOICE:
                raise

    def _guild(self, guild_id: int) -> discord.Guild:
        guild = self._client.get_guild(guild_id)
        if guild is None:
            raise LookupError(f"The bot is not in server {guild_id}")
        return guild

    def _voice_channel(self, channel_id: int) -> discord.VoiceChannel:
        channel = self._client.get_channel(channel_id)
        if not isinstance(channel, discord.VoiceChannel):
            raise LookupError(f"Voice channel {channel_id} not found")
        return channel


async def _within_rate_limit[T](change: Awaitable[T]) -> T:
    """Await a change, turning a long Discord rate limit into TryAgainLater.

    The client is created with max_ratelimit_timeout, so discord.py raises
    RateLimited instead of waiting, for example, 10 minutes for a third rename.
    """
    try:
        return await change
    except discord.RateLimited as error:
        raise TryAgainLater(error.retry_after) from error
