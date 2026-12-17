"""Feature 1: create a temporary voice channel for a member who joined a trigger channel."""

from bot.core.domain.errors import AlreadyHostsChannel, NotInTriggerChannel
from bot.core.domain.temp_channel import (
    SETUP_TIME_LIMIT,
    USER_LIMIT,
    Phase,
    TempChannel,
    temporary_name,
)
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.clock import Clock
from bot.core.ports.driven.voice_platform import VoicePlatform
from bot.core.ports.driving.commands.create_channel import (
    CreateChannelRequest,
    CreateChannelUseCase,
    CreatedChannel,
)
from bot.core.use_cases.empty_channels import close_if_empty


class CreateChannel(CreateChannelUseCase):
    def __init__(
        self,
        *,
        platform: VoicePlatform,
        repository: ChannelRepository,
        clock: Clock,
        trigger_channel_ids: frozenset[int],
    ) -> None:
        self._platform = platform
        self._repository = repository
        self._clock = clock
        self._trigger_channel_ids = trigger_channel_ids

    async def execute(self, request: CreateChannelRequest) -> CreatedChannel:
        if request.trigger_channel_id not in self._trigger_channel_ids:
            raise NotInTriggerChannel
        if not await self._is_in_trigger_channel(request):
            raise NotInTriggerChannel

        # A member hosts one channel at a time. If their channel has nobody in
        # it, or no longer exists, it should already have been closed (for
        # example, it emptied while the bot was offline): close it now, so it
        # does not stop them.
        hosted = await self._repository.get_open_hosted_by(request.member_id)
        if hosted is not None and not await close_if_empty(
            self._platform, self._repository, hosted.channel_id
        ):
            raise AlreadyHostsChannel(hosted.channel_id)

        # Create the channel in Discord, save its row, then move the host in
        # (Architecture.md). The channel is named after its host until they
        # start the conversation.
        name = temporary_name(request.member_name)
        channel_id = await self._platform.create_voice_channel(
            guild_id=request.guild_id,
            name=name,
            user_limit=USER_LIMIT,
            in_category_of=request.trigger_channel_id,
        )

        # The host's time to start the conversation runs from now.
        deadline = self._clock.now() + SETUP_TIME_LIMIT
        try:
            await self._repository.add(
                TempChannel(
                    channel_id=channel_id,
                    guild_id=request.guild_id,
                    host_id=request.member_id,
                    name=name,
                    phase=Phase.SETUP,
                    deadline=deadline,
                )
            )
        except Exception:
            await self._platform.delete_channel(channel_id)
            raise

        try:
            moved = False
            # The member may have left while the channel was being created.
            if await self._is_in_trigger_channel(request):
                moved = await self._platform.move_member(
                    guild_id=request.guild_id,
                    member_id=request.member_id,
                    channel_id=channel_id,
                )
        except Exception:
            await self._close(channel_id)
            raise

        if not moved:
            # Nobody is in the new channel, and empty channels are only cleaned
            # up when someone leaves them, so it would stay empty until its
            # deadline.
            await self._close(channel_id)
            raise NotInTriggerChannel

        return CreatedChannel(channel_id=channel_id, deadline=deadline)

    async def _is_in_trigger_channel(self, request: CreateChannelRequest) -> bool:
        return await self._platform.is_member_in_channel(
            member_id=request.member_id, channel_id=request.trigger_channel_id
        )

    async def _close(self, channel_id: int) -> None:
        await self._platform.delete_channel(channel_id)
        await self._repository.end(channel_id)
