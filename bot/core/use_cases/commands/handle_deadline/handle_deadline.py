"""Features 2, 5 and 6: act on a channel's deadline once it has passed."""

from bot.core.domain.temp_channel import EXTENSION_OFFER_TIME, Phase, phase_after_deadline
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.clock import Clock
from bot.core.ports.driven.voice_platform import VoicePlatform
from bot.core.ports.driving.commands.housekeeping import (
    DeadlineOutcome,
    HandleDeadlineUseCase,
    OfferExtension,
    WaitUntil,
)
from bot.core.use_cases.server_mutes import unmute_everyone


class HandleDeadline(HandleDeadlineUseCase):
    def __init__(
        self, *, platform: VoicePlatform, repository: ChannelRepository, clock: Clock
    ) -> None:
        self._platform = platform
        self._repository = repository
        self._clock = clock

    async def execute(self, channel_id: int) -> DeadlineOutcome:
        # Each pass either acts, or finds that the host moved the channel on in
        # the meantime and looks again. Phases only move forward, so this ends.
        while True:
            channel = await self._repository.get_open(channel_id)
            if channel is None:
                return None  # It ended already, for example because everyone left.

            now = self._clock.now()
            if channel.phase is not Phase.CLOSING and now < channel.deadline:
                # The deadline moved since the caller asked: the host started
                # the conversation, or took the extra time.
                return WaitUntil(channel.deadline)

            next_phase = phase_after_deadline(channel.phase)
            if next_phase is Phase.TIME_UP:
                # The conversation goes on while the host is offered extra time.
                offer_ends = now + EXTENSION_OFFER_TIME
                if await self._repository.advance(
                    channel_id, from_phase=channel.phase, to_phase=next_phase, deadline=offer_ends
                ):
                    return OfferExtension(host_id=channel.host_id, deadline=offer_ends)
                continue

            # Mark the channel CLOSING before deleting it, so the host can no
            # longer start or extend the conversation, and a failed delete is
            # tried again on the next call, even after a restart.
            if channel.phase is not Phase.CLOSING and not await self._repository.advance(
                channel_id, from_phase=channel.phase, to_phase=Phase.CLOSING, deadline=now
            ):
                continue
            # Deleting the channel disconnects everyone in it.
            await unmute_everyone(self._platform, self._repository, channel)
            await self._platform.delete_channel(channel_id)
            await self._repository.end(channel_id)
            return None
