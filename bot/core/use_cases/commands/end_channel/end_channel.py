"""The host ends their channel early, with an End button."""

from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.voice_platform import VoicePlatform
from bot.core.ports.driving.commands.conversation import EndChannelUseCase, HostActionRequest
from bot.core.use_cases.host_access import require_host
from bot.core.use_cases.server_mutes import unmute_everyone


class EndChannel(EndChannelUseCase):
    def __init__(self, *, platform: VoicePlatform, repository: ChannelRepository) -> None:
        self._platform = platform
        self._repository = repository

    async def execute(self, request: HostActionRequest) -> None:
        channel = await require_host(self._repository, request.channel_id, request.actor_id)
        # Deleting the channel disconnects everyone in it. Its timer then finds
        # it ended and stops.
        await unmute_everyone(self._platform, self._repository, channel)
        await self._platform.delete_channel(channel.channel_id)
        await self._repository.end(channel.channel_id)
