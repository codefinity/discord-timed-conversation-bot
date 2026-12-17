"""Feature 3: the channel's status shows the minutes that have passed, out of all of them, in front of the topic."""

from datetime import datetime, timedelta

from bot.core.domain.temp_channel import (
    Phase,
    minutes_left,
    progress_status,
    time_up_status,
    total_minutes,
)
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.clock import Clock
from bot.core.ports.driven.voice_platform import VoicePlatform
from bot.core.ports.driving.commands.housekeeping import RefreshStatusUseCase


class RefreshStatus(RefreshStatusUseCase):
    def __init__(
        self, *, platform: VoicePlatform, repository: ChannelRepository, clock: Clock
    ) -> None:
        self._platform = platform
        self._repository = repository
        self._clock = clock

    async def execute(self, channel_id: int) -> datetime | None:
        channel = await self._repository.get_open(channel_id)
        if channel is None or channel.topic is None or channel.duration_minutes is None:
            return None  # Ended, or the conversation has not started yet.

        match channel.phase:
            case Phase.TIME_UP:
                await self._platform.set_status(channel_id, time_up_status(channel.topic))
                return None
            case Phase.RUNNING | Phase.EXTENDED:
                now = self._clock.now()
                if now >= channel.deadline:
                    # HandleDeadline takes over: it offers extra time, after
                    # which the status says the time is up, or deletes the channel.
                    return None
                # Counted back from the deadline, so the count ends on the
                # total at the deadline. The extra time runs from the host's
                # click, so the conversation's length counts as passed then.
                total = total_minutes(channel.duration_minutes, channel.phase)
                left = minutes_left(channel.deadline, now)
                await self._platform.set_status(
                    channel_id, progress_status(channel.topic, max(total - left, 0), total)
                )
                # The count goes up on whole minutes before the deadline. The
                # last step is the deadline itself, which HandleDeadline handles.
                next_change = channel.deadline - timedelta(minutes=left - 1)
                return next_change if next_change < channel.deadline else None
            case _:
                return None  # The channel is being deleted.
