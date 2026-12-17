"""Bring the database in line with Discord after the bot (re)connects."""

import logging

from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driving.commands.housekeeping import (
    CloseEmptyChannelUseCase,
    ReconcileUseCase,
    SyncServerMuteUseCase,
)

log = logging.getLogger(__name__)


class Reconcile(ReconcileUseCase):
    def __init__(
        self,
        *,
        repository: ChannelRepository,
        close_empty_channel: CloseEmptyChannelUseCase,
        sync_server_mute: SyncServerMuteUseCase,
    ) -> None:
        self._repository = repository
        self._close_empty_channel = close_empty_channel
        self._sync_server_mute = sync_server_mute

    async def execute(self) -> None:
        # Closing an open channel that is empty or gone is exactly what is
        # needed for channels that changed while the bot was offline.
        for channel in await self._repository.list_open():
            try:
                await self._close_empty_channel.execute(channel.channel_id)
            except Exception:
                # Carry on, so one failing channel does not stop the others.
                log.exception("Could not reconcile channel %s", channel.channel_id)

        # Then the mutes, once the channels that ended have forgotten theirs.
        # Muted speakers may have left, or come back, while the bot was offline.
        members = set(await self._repository.list_server_mutes())
        for channel in await self._repository.list_open():
            for member_id in await self._repository.list_muted(channel.channel_id):
                members.add((channel.guild_id, member_id))
        for guild_id, member_id in sorted(members):
            try:
                await self._sync_server_mute.execute(guild_id, member_id)
            except Exception:
                log.exception("Could not update the server mute of %s", member_id)
