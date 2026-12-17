"""Feature 9: the host bans a speaker from their channel."""

import logging

from bot.core.domain.temp_channel import check_can_moderate
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.voice_platform import VoicePlatform
from bot.core.ports.driving.commands.speakers import BanSpeakerUseCase, SpeakerRequest
from bot.core.use_cases.host_access import require_host
from bot.core.use_cases.server_mutes import sync_server_mute

log = logging.getLogger(__name__)


class BanSpeaker(BanSpeakerUseCase):
    def __init__(self, *, platform: VoicePlatform, repository: ChannelRepository) -> None:
        self._platform = platform
        self._repository = repository

    async def execute(self, request: SpeakerRequest) -> None:
        channel = await require_host(self._repository, request.channel_id, request.actor_id)
        check_can_moderate(channel, request.member_id)

        # Banned first, so they can't come straight back.
        await self._platform.ban_member(channel_id=channel.channel_id, member_id=request.member_id)

        # A banned speaker can't come back to be muted. Lift a server mute the
        # bot applied while they are still connected: Discord can't change
        # the mute of a member who isn't.
        await self._repository.unmute(channel.channel_id, request.member_id)
        try:
            await sync_server_mute(self._platform, self._repository, channel.guild_id, request.member_id)
        except Exception:
            # Disconnecting them matters more. The mute is lifted when they next join voice.
            log.warning("Could not unmute %s before banning them", request.member_id, exc_info=True)

        await self._platform.disconnect_member(channel_id=channel.channel_id, member_id=request.member_id)
