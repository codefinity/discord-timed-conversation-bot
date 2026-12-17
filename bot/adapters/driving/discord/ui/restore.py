"""The panels each open channel shows, rebuilt from the core's state after the bot restarts.

The bot's messages from before a restart are deleted (panels.delete_stale_messages)
and these are posted in their place, so the chat again has live countdowns at
its bottom.
"""

from datetime import datetime, timedelta

from bot.adapters.driving.discord.ui.conversation import (
    conversation_panel,
    extension_offer,
    extension_panel,
)
from bot.adapters.driving.discord.ui.panels import Panel
from bot.adapters.driving.discord.ui.setup import setup_prompt
from bot.core.domain.temp_channel import EXTENSION_OFFER_TIME, Phase
from bot.core.ports.driving.commands.conversation import StartedConversation
from bot.core.ports.driving.queries.conversation import OpenChannel


def panels_for(channel: OpenChannel, name: str) -> list[Panel]:
    """The panels the channel shows in its phase, top to bottom. name is the channel's current name."""
    match channel.phase:
        case Phase.SETUP:
            return [setup_prompt(channel.host_id, channel.deadline)]
        case Phase.RUNNING:
            return _conversation(channel, name, ends_at=channel.deadline)
        case Phase.TIME_UP:
            # The offer was made when the conversation's time was up, so it
            # ended about EXTENSION_OFFER_TIME before the offer does.
            ended_at = channel.deadline - EXTENSION_OFFER_TIME
            return [
                *_conversation(channel, name, ends_at=ended_at),
                extension_offer(channel.host_id, channel.deadline),
            ]
        case Phase.EXTENDED:
            return [extension_panel(channel.deadline)]
        case _:
            return []  # The channel is being deleted.


def _conversation(channel: OpenChannel, name: str, *, ends_at: datetime) -> list[Panel]:
    if channel.duration_minutes is None or channel.topic is None:
        return []  # Not started: nothing to show.
    started = StartedConversation(
        name=name,
        topic=channel.topic,
        duration=timedelta(minutes=channel.duration_minutes),
        deadline=ends_at,
    )
    return [conversation_panel(channel.host_id, started)]
