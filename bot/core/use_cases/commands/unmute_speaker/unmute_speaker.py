"""Feature 8: the host unmutes a speaker they muted."""

from bot.core.domain.temp_channel import check_can_moderate
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.voice_platform import VoicePlatform
from bot.core.ports.driving.commands.speakers import SpeakerRequest, UnmuteSpeakerUseCase
from bot.core.use_cases.host_access import require_host
from bot.core.use_cases.server_mutes import sync_server_mute


class UnmuteSpeaker(UnmuteSpeakerUseCase):
    def __init__(self, *, platform: VoicePlatform, repository: ChannelRepository) -> None:
        self._platform = platform
        self._repository = repository

    async def execute(self, request: SpeakerRequest) -> None:
        channel = await require_host(self._repository, request.channel_id, request.actor_id)
        check_can_moderate(channel, request.member_id)

        # If lifting the server mute fails, it is lifted the next time the
        # speaker moves, or when the host tries again.
        await self._repository.unmute(channel.channel_id, request.member_id)
        await sync_server_mute(self._platform, self._repository, channel.guild_id, request.member_id)
