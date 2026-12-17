"""Features 2 and 3: the host starts the conversation, choosing its name, topic and length."""

from dataclasses import replace
from datetime import timedelta

from bot.core.domain.errors import ConversationAlreadyStarted, NotATempChannel, TryAgainLater
from bot.core.domain.temp_channel import (
    Phase,
    check_can_start,
    clean_duration,
    clean_topic,
    conversation_name,
)
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.clock import Clock
from bot.core.ports.driven.voice_platform import VoicePlatform
from bot.core.ports.driving.commands.conversation import (
    StartConversationRequest,
    StartConversationUseCase,
    StartedConversation,
)
from bot.core.use_cases.host_access import require_host


class StartConversation(StartConversationUseCase):
    def __init__(
        self, *, platform: VoicePlatform, repository: ChannelRepository, clock: Clock
    ) -> None:
        self._platform = platform
        self._repository = repository
        self._clock = clock

    async def execute(self, request: StartConversationRequest) -> StartedConversation:
        channel = await require_host(self._repository, request.channel_id, request.actor_id)
        minutes = clean_duration(request.duration_minutes)
        name = conversation_name(request.name)
        topic = clean_topic(request.topic)
        now = self._clock.now()
        check_can_start(channel, now)
        current_name = await self._platform.get_channel_name(channel.channel_id)
        if current_name is None:
            raise NotATempChannel  # Deleted in Discord, and its end not recorded yet.

        # Start the timer before changing Discord: the host has answered in
        # time, so the setup countdown must not run out while the changes are
        # made, and the channel stays even if Discord refuses them.
        duration = timedelta(minutes=minutes)
        deadline = now + duration
        if not await self._repository.advance(
            channel.channel_id,
            from_phase=Phase.SETUP,
            to_phase=Phase.RUNNING,
            deadline=deadline,
            duration_minutes=minutes,
            topic=topic,
        ):
            # Since the check above, the setup time ran out, the channel
            # ended, or a second popup started the conversation.
            latest = await self._repository.get_open(channel.channel_id)
            if latest is None:
                raise NotATempChannel
            check_can_start(latest, now)
            raise ConversationAlreadyStarted

        # Only Discord is updated: the database keeps the name the channel was
        # created with (see Data Ownership in Architecture.md). Discord allows
        # two renames every 10 minutes, so keeping the name does not spend one.
        # The status, with the topic, is RefreshStatus's job.
        started = StartedConversation(name=name, topic=topic, duration=duration, deadline=deadline)
        if name != current_name:
            try:
                await self._platform.rename_channel(channel.channel_id, name)
            except TryAgainLater:
                return replace(started, discord_updated=False)
        return started
