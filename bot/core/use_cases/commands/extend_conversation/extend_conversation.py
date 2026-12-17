"""Feature 5: once the conversation's time is up, the host takes 5 more minutes."""

from datetime import datetime

from bot.core.domain.errors import ExtensionExpired, NotATempChannel
from bot.core.domain.temp_channel import EXTENSION_TIME, Phase, check_can_extend
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.clock import Clock
from bot.core.ports.driving.commands.conversation import (
    ExtendConversationUseCase,
    HostActionRequest,
)
from bot.core.use_cases.host_access import require_host


class ExtendConversation(ExtendConversationUseCase):
    def __init__(self, *, repository: ChannelRepository, clock: Clock) -> None:
        self._repository = repository
        self._clock = clock

    async def execute(self, request: HostActionRequest) -> datetime:
        channel = await require_host(self._repository, request.channel_id, request.actor_id)
        now = self._clock.now()
        check_can_extend(channel, now)

        # The extra time runs from when the host takes it, so they get all of it.
        deadline = now + EXTENSION_TIME
        if not await self._repository.advance(
            channel.channel_id,
            from_phase=Phase.TIME_UP,
            to_phase=Phase.EXTENDED,
            deadline=deadline,
        ):
            # The offer ran out (and the channel is being deleted) or was taken
            # from a second click, since the check above.
            latest = await self._repository.get_open(channel.channel_id)
            if latest is None:
                raise NotATempChannel
            check_can_extend(latest, now)
            raise ExtensionExpired
        return deadline
