"""Feature 7: the host mutes a speaker in their channel."""

from bot.core.domain.temp_channel import check_can_moderate
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.voice_platform import VoicePlatform
from bot.core.ports.driving.commands.speakers import MuteSpeakerUseCase, SpeakerRequest
from bot.core.use_cases.host_access import require_host
from bot.core.use_cases.server_mutes import sync_server_mute


class MuteSpeaker(MuteSpeakerUseCase):
    def __init__(self, *, platform: VoicePlatform, repository: ChannelRepository) -> None:
        self._platform = platform
        self._repository = repository

    async def execute(self, request: SpeakerRequest) -> None:
        channel = await require_host(self._repository, request.channel_id, request.actor_id)
        check_can_moderate(channel, request.member_id)

        await self._repository.mute(channel.channel_id, request.member_id)
        try:
            await sync_server_mute(self._platform, self._repository, channel.guild_id, request.member_id)
        except Exception:
            # The host is told it failed, so don't mute the speaker later
            # behind their back, the next time the speaker joins.
            await self._repository.unmute(channel.channel_id, request.member_id)
            raise
