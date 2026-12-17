"""Features 2 and 3: what the Start Timed Conversation popup offers, if the actor may open it."""

from bot.core.domain.temp_channel import DURATION_CHOICES, check_can_start
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.clock import Clock
from bot.core.ports.driving.queries.conversation import (
    ConversationSetup,
    GetConversationSetupRequest,
    GetConversationSetupUseCase,
)
from bot.core.use_cases.host_access import require_host


class GetConversationSetup(GetConversationSetupUseCase):
    def __init__(self, *, repository: ChannelRepository, clock: Clock) -> None:
        self._repository = repository
        self._clock = clock

    async def execute(self, request: GetConversationSetupRequest) -> ConversationSetup:
        channel = await require_host(self._repository, request.channel_id, request.actor_id)
        check_can_start(channel, self._clock.now())
        return ConversationSetup(
            channel_id=channel.channel_id,
            deadline=channel.deadline,
            duration_choices=DURATION_CHOICES,
        )
