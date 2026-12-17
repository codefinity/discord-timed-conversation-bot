"""The host check shared by the host's commands and queries."""

from bot.core.domain.errors import NotATempChannel, NotTheHost
from bot.core.domain.temp_channel import TempChannel
from bot.core.ports.driven.channel_repository import ChannelRepository


async def require_host(repository: ChannelRepository, channel_id: int, actor_id: int) -> TempChannel:
    """Return the channel if the actor hosts it, or raise NotATempChannel or NotTheHost.

    Everyone in the channel can click its buttons, so this check, and not the
    UI, is what stops a guest.
    """
    channel = await repository.get_open(channel_id)
    if channel is None:
        raise NotATempChannel
    if channel.host_id != actor_id:
        raise NotTheHost
    return channel
