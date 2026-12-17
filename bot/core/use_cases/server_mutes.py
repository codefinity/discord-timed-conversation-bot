"""Keeping the server mutes the bot applies in line with the hosts' mutes, shared by the commands that mute."""

import logging

from bot.core.domain.temp_channel import TempChannel
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.voice_platform import VoicePlatform

log = logging.getLogger(__name__)


async def sync_server_mute(
    platform: VoicePlatform, repository: ChannelRepository, guild_id: int, member_id: int
) -> None:
    """Server mute the member while they are in a channel whose host muted them, and lift it once they aren't.

    Discord's server mute is the only mute that takes effect at once (a
    channel's Speak permission applies only when a member next joins). But it
    applies across the whole server and stays when the member leaves the
    channel, so the bot records each server mute it applies, and lifts it once
    the member is connected anywhere else. Discord can only change the mute
    of a member connected to voice: for one who isn't, nothing happens until
    they connect again, when this runs again.

    A server mute the bot did not apply, such as a moderator's, is left alone.
    """
    connection = await platform.get_voice_connection(guild_id=guild_id, member_id=member_id)
    if connection is None:
        return

    if member_id in await repository.list_muted(connection.channel_id):
        if not connection.server_muted:
            # Recorded first: a server mute the bot didn't record would never be lifted.
            await repository.record_server_mute(guild_id, member_id)
            await platform.set_server_mute(guild_id=guild_id, member_id=member_id, muted=True)
    elif await repository.has_server_mute(guild_id, member_id):
        if connection.server_muted and not await platform.set_server_mute(
            guild_id=guild_id, member_id=member_id, muted=False
        ):
            return  # They disconnected meanwhile: lifted when they connect again.
        await repository.forget_server_mute(guild_id, member_id)


async def unmute_everyone(platform: VoicePlatform, repository: ChannelRepository, channel: TempChannel) -> None:
    """Unmute the channel's muted speakers, just before the channel is deleted.

    Deleting a channel disconnects everyone in it, and Discord can't unmute a
    member who isn't connected. A failure is logged and the deletion goes
    ahead: the mute is then lifted when the speaker next joins voice.
    """
    for member_id in await repository.list_muted(channel.channel_id):
        await repository.unmute(channel.channel_id, member_id)
        try:
            await sync_server_mute(platform, repository, channel.guild_id, member_id)
        except Exception:
            log.warning("Could not unmute %s before deleting their channel", member_id, exc_info=True)
