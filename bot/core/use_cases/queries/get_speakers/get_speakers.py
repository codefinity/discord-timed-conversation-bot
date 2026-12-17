"""Features 7 to 9: whom the host can mute, unmute or ban."""

from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.voice_platform import VoicePlatform
from bot.core.ports.driving.queries.speakers import (
    GetSpeakersRequest,
    GetSpeakersUseCase,
    Speakers,
)
from bot.core.use_cases.host_access import require_host


class GetSpeakers(GetSpeakersUseCase):
    def __init__(self, *, platform: VoicePlatform, repository: ChannelRepository) -> None:
        self._platform = platform
        self._repository = repository

    async def execute(self, request: GetSpeakersRequest) -> Speakers:
        channel = await require_host(self._repository, request.channel_id, request.actor_id)
        in_channel = [
            member_id
            for member_id in await self._platform.list_members(channel.channel_id)
            if member_id != channel.host_id
        ]
        muted = await self._repository.list_muted(channel.channel_id)
        return Speakers(
            can_mute=tuple(member_id for member_id in in_channel if member_id not in muted),
            can_unmute=tuple(member_id for member_id in muted if member_id != channel.host_id),
            can_ban=tuple(in_channel),
        )
