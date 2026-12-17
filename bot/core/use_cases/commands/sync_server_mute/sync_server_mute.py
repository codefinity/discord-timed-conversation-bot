"""Features 7 to 9: a muted speaker is muted in the channel whose host muted them, and nowhere else."""

from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.voice_platform import VoicePlatform
from bot.core.ports.driving.commands.housekeeping import SyncServerMuteUseCase
from bot.core.use_cases.server_mutes import sync_server_mute


class SyncServerMute(SyncServerMuteUseCase):
    def __init__(self, *, platform: VoicePlatform, repository: ChannelRepository) -> None:
        self._platform = platform
        self._repository = repository

    async def execute(self, guild_id: int, member_id: int) -> None:
        await sync_server_mute(self._platform, self._repository, guild_id, member_id)
