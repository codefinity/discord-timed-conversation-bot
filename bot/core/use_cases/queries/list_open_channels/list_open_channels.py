"""Every open channel, so the bot can watch its deadline and show its messages again after it starts."""

from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driving.queries.conversation import ListOpenChannelsUseCase, OpenChannel


class ListOpenChannels(ListOpenChannelsUseCase):
    def __init__(self, *, repository: ChannelRepository) -> None:
        self._repository = repository

    async def execute(self) -> list[OpenChannel]:
        return [
            OpenChannel(
                channel_id=channel.channel_id,
                host_id=channel.host_id,
                phase=channel.phase,
                deadline=channel.deadline,
                duration_minutes=channel.duration_minutes,
                topic=channel.topic,
            )
            for channel in await self._repository.list_open()
        ]
