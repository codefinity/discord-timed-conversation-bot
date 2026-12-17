"""Replies and error handling shared by the Discord UI."""

import logging
from datetime import timedelta
from typing import TYPE_CHECKING, cast

import discord

from bot.core.domain.errors import (
    AlreadyExtended,
    AlreadyHostsChannel,
    CannotModerateHost,
    ConversationAlreadyStarted,
    DomainError,
    ExtensionExpired,
    ExtensionNotOffered,
    InvalidChannelName,
    InvalidDuration,
    InvalidTopic,
    NotATempChannel,
    NotInTriggerChannel,
    NotTheHost,
    SetupTimeUp,
    TryAgainLater,
)
from bot.core.domain.temp_channel import (
    DURATION_CHOICES,
    EXTENSION_TIME,
    NAME_MAX_LENGTH,
    SETUP_TIME_LIMIT,
    TOPIC_MAX_LENGTH,
)

if TYPE_CHECKING:
    from bot.adapters.driving.discord.client import TimedConversationClient

log = logging.getLogger(__name__)


def client_of(interaction: discord.Interaction) -> "TimedConversationClient":
    return cast("TimedConversationClient", interaction.client)


def minutes(span: timedelta) -> str:
    """A whole number of minutes in words, such as "5 minutes"."""
    count = round(span.total_seconds() / 60)
    return f"{count} minute" if count == 1 else f"{count} minutes"


def duration_choices(choices: tuple[int, ...] = DURATION_CHOICES) -> str:
    """The conversation lengths in words, such as "20, 30, 40 or 50 minutes"."""
    *others, last = (str(choice) for choice in choices)
    return f"{', '.join(others)} or {last} minutes" if others else f"{last} minutes"


def explain(error: DomainError) -> str:
    """Tell the member, in plain words, why the bot refused."""
    match error:
        case InvalidChannelName():
            return f"The channel name must be 1 to {NAME_MAX_LENGTH} characters long."
        case InvalidTopic():
            return f"The topic must be 1 to {TOPIC_MAX_LENGTH} characters long."
        case InvalidDuration():
            return f"Choose how long to talk: {duration_choices()}."
        case NotInTriggerChannel():
            return "You left the channel before yours was ready. Join it again to get one."
        case AlreadyHostsChannel(channel_id=channel_id):
            return (
                f"You already host <#{channel_id}>, and you can host only one channel at a time. "
                "Join it, or come back here once everyone has left it."
            )
        case NotATempChannel():
            return "This button no longer works: this channel has ended, or I didn't create it."
        case NotTheHost():
            return "Only the channel's host can do that."
        case ConversationAlreadyStarted():
            return "The conversation has already started."
        case SetupTimeUp():
            return (
                f"Too late: the {minutes(SETUP_TIME_LIMIT)} to start the conversation are up, "
                "so this channel is being deleted."
            )
        case ExtensionNotOffered():
            return (
                f"You can add {minutes(EXTENSION_TIME)} only once the conversation's time is up."
            )
        case ExtensionExpired():
            return "Too late: the time to extend the conversation is up, so this channel is being deleted."
        case AlreadyExtended():
            return "The conversation has already been extended. It can be extended only once."
        case CannotModerateHost():
            return "You can't mute, unmute or ban yourself."
        case TryAgainLater(retry_after=seconds):
            return f"Discord limits how often this can change. Try again {_when(seconds)}."
        case _:
            return "I couldn't do that."


def _when(seconds: float) -> str:
    """When a wait of this many seconds ends, as a timestamp Discord shows as "in 9 minutes",
    "in 17 hours" and so on, in each reader's own time, and counts down by itself."""
    return discord.utils.format_dt(discord.utils.utcnow() + timedelta(seconds=seconds), "R")


async def reply(interaction: discord.Interaction, message: str) -> None:
    """Send a reply only the member can see, whether or not the interaction was answered yet."""
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


async def refuse(interaction: discord.Interaction, error: DomainError) -> None:
    await reply(interaction, explain(error))


async def report_failure(interaction: discord.Interaction, error: Exception) -> None:
    """Log an unexpected error and tell the member something went wrong."""
    log.error("Handling an interaction failed", exc_info=error)
    if isinstance(error, discord.Forbidden):
        message = (
            "I'm missing a permission I need for that. "
            "Ask a server admin to check my permissions."
        )
    else:
        message = "Something went wrong. Please try again."
    try:
        await reply(interaction, message)
    except discord.HTTPException:
        log.warning("Could not tell the member that handling their interaction failed", exc_info=True)


def creation_refusal(error: DomainError) -> str:
    """Tell a member in a trigger channel why the bot created no channel for them."""
    if isinstance(error, TryAgainLater):
        return (
            "Discord isn't letting me create any more channels in this server for now. "
            f"Try again {_when(error.retry_after)}."
        )
    return explain(error)


def creation_failure(error: Exception) -> str:
    """Tell a member in a trigger channel that something unexpected stopped their channel."""
    if isinstance(error, discord.Forbidden):
        return (
            "I couldn't create your channel because I'm missing a permission. "
            "Ask a server admin to check my permissions."
        )
    return "Something went wrong while creating your channel. Leave this channel and join it again."
