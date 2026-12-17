"""The temporary voice channel, its timed conversation, and the rules for its settings."""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from bot.core.domain.errors import (
    AlreadyExtended,
    CannotModerateHost,
    ConversationAlreadyStarted,
    ExtensionExpired,
    ExtensionNotOffered,
    InvalidChannelName,
    InvalidDuration,
    InvalidTopic,
    SetupTimeUp,
)

# Features.md 4: "The number of users allowed should be 5." Discord's user
# limit counts everyone in the channel, the host included.
USER_LIMIT = 5

# Features.md 2: how long the host has, once the channel is created, to start
# the conversation. A channel whose conversation has not started by then is
# deleted.
SETUP_TIME_LIMIT = timedelta(minutes=2)

# Features.md 3c: the conversation lengths the host can choose from, in minutes.
DURATION_CHOICES = (20, 30, 40, 50)

# Features.md 5 and 6: once the conversation's time is up, the host can add
# this much, once. The channel is deleted when the extra time is up.
EXTENSION_TIME = timedelta(minutes=5)

# How long the offer of extra time stays open once the conversation's time is
# up. The conversation goes on meanwhile. If the host has not taken the extra
# time by then, the channel is deleted.
EXTENSION_OFFER_TIME = timedelta(minutes=1)

# Discord allows channel names of 1 to 100 characters.
CHANNEL_NAME_MAX_LENGTH = 100

# Features.md 1: a new channel is called "<member>'s Channel" until its host names it.
TEMPORARY_NAME_SUFFIX = "'s Channel"

# Features.md 3: once the conversation has started, the channel's name is the
# host's name for it after this icon, such as "⏱️Book club". The icon is the
# stopwatch with the variation selector that asks for its emoji form: 2
# characters, in Python and in UTF-16.
CONVERSATION_ICON = "\N{STOPWATCH}\N{VARIATION SELECTOR-16}"

# The longest name the host can choose: room is kept for the icon.
NAME_MAX_LENGTH = CHANNEL_NAME_MAX_LENGTH - len(CONVERSATION_ICON)

# Voice channels have no topic, so the topic is shown as the channel's status,
# which allows 500 characters. Features.md 3: in front of it go the minutes
# that have passed out of the conversation's total, such as "12/30 min".
STATUS_MAX_LENGTH = 500
PROGRESS_STATUS = "\N{HOURGLASS WITH FLOWING SAND} {elapsed}/{total} min \N{MIDDLE DOT} {topic}"
TIME_UP_STATUS = "\N{ALARM CLOCK} Time's up \N{MIDDLE DOT} {topic}"

# The longest a conversation can last, in minutes: the longest length and the extra time.
_LONGEST_TOTAL = max(DURATION_CHOICES) + EXTENSION_TIME // timedelta(minutes=1)

# The longest topic the host can choose: room is kept for the longest progress in front of it.
TOPIC_MAX_LENGTH = STATUS_MAX_LENGTH - max(
    len(PROGRESS_STATUS.format(elapsed=_LONGEST_TOTAL, total=_LONGEST_TOTAL, topic="")),
    len(TIME_UP_STATUS.format(topic="")),
)


class Phase(StrEnum):
    """Where a channel is in its life. Each phase ends at the channel's deadline."""

    SETUP = "setup"
    """Waiting for the host to start the conversation, for SETUP_TIME_LIMIT."""
    RUNNING = "running"
    """The conversation is running, for the duration the host chose."""
    TIME_UP = "time_up"
    """The duration is over. The host is offered EXTENSION_TIME more, for EXTENSION_OFFER_TIME."""
    EXTENDED = "extended"
    """The host took the extra time."""
    CLOSING = "closing"
    """The time is up for good, and the bot is deleting the channel."""


# What each phase turns into when its deadline passes.
_AFTER_DEADLINE = {
    Phase.SETUP: Phase.CLOSING,  # The host did not start the conversation in time.
    Phase.RUNNING: Phase.TIME_UP,  # Offer the host extra time.
    Phase.TIME_UP: Phase.CLOSING,  # The host did not take it.
    Phase.EXTENDED: Phase.CLOSING,  # The extra time is over.
    Phase.CLOSING: Phase.CLOSING,  # Deleting the channel failed last time: try again.
}


def phase_after_deadline(phase: Phase) -> Phase:
    """The phase a channel moves to when its current phase's deadline passes."""
    return _AFTER_DEADLINE[phase]


@dataclass(frozen=True)
class TempChannel:
    """A voice channel the bot created, the member who hosts it, and where its conversation is."""

    channel_id: int
    guild_id: int
    host_id: int
    name: str
    """The name the channel was created with. Discord owns its current name."""
    phase: Phase
    deadline: datetime
    """When the current phase ends (timezone-aware)."""
    duration_minutes: int | None = None
    """The conversation length the host chose, once they have started it."""
    topic: str | None = None
    """The topic the host chose, once they have started the conversation.

    It is kept here because the channel's status shows it after the minutes
    that have passed, which change every minute, and Discord does not let the bot read the
    status back.
    """


def temporary_name(host_name: str) -> str:
    """The name a new channel has until its host chooses one, such as "Nikhil's Channel"."""
    host_name = host_name.strip()[: CHANNEL_NAME_MAX_LENGTH - len(TEMPORARY_NAME_SUFFIX)]
    return f"{host_name}{TEMPORARY_NAME_SUFFIX}" if host_name else "Channel"


def conversation_name(raw: str) -> str:
    """Return the channel's name for the name the host typed, or raise InvalidChannelName.

    The name is trimmed, and the icon put in front, such as "⏱️Book club".
    An icon the host typed in front is dropped, so a name never starts with two.
    """
    name = raw.strip().removeprefix(CONVERSATION_ICON).removeprefix("\N{STOPWATCH}").strip()
    if not 1 <= len(name) <= NAME_MAX_LENGTH:
        raise InvalidChannelName
    return CONVERSATION_ICON + name


def total_minutes(duration_minutes: int, phase: Phase) -> int:
    """How long the conversation lasts in all: the length the host chose, and the extra time once they have taken it."""
    extra = EXTENSION_TIME if phase is Phase.EXTENDED else timedelta(0)
    return duration_minutes + extra // timedelta(minutes=1)


def minutes_left(deadline: datetime, now: datetime) -> int:
    """Whole minutes left until the deadline, counting part of a minute as a whole one."""
    return math.ceil((deadline - now) / timedelta(minutes=1))


def progress_status(topic: str, elapsed: int, total: int) -> str:
    """The channel's status while the conversation runs, such as "⏳ 12/30 min · Dune".

    In front of the topic: the whole minutes that have passed, out of all of them.
    """
    return PROGRESS_STATUS.format(elapsed=elapsed, total=total, topic=topic)


def time_up_status(topic: str) -> str:
    """The channel's status while the host is offered extra time, such as "⏰ Time's up · Dune"."""
    return TIME_UP_STATUS.format(topic=topic)


def clean_topic(raw: str) -> str:
    """Return the topic without surrounding spaces, or raise InvalidTopic. A topic is required."""
    topic = raw.strip()
    if not 1 <= len(topic) <= TOPIC_MAX_LENGTH:
        raise InvalidTopic
    return topic


def clean_duration(minutes: int) -> int:
    """Return the conversation length in minutes, or raise InvalidDuration."""
    if minutes not in DURATION_CHOICES:
        raise InvalidDuration
    return minutes


def check_can_start(channel: TempChannel, now: datetime) -> None:
    """Raise unless the host can still start the channel's conversation."""
    match channel.phase:
        case Phase.SETUP if now < channel.deadline:
            return
        case Phase.SETUP | Phase.CLOSING:
            raise SetupTimeUp
        case _:
            raise ConversationAlreadyStarted


def check_can_extend(channel: TempChannel, now: datetime) -> None:
    """Raise unless the host can take the extra time now."""
    match channel.phase:
        case Phase.TIME_UP if now < channel.deadline:
            return
        case Phase.TIME_UP | Phase.CLOSING:
            raise ExtensionExpired
        case Phase.EXTENDED:
            raise AlreadyExtended
        case _:
            raise ExtensionNotOffered


def check_can_moderate(channel: TempChannel, member_id: int) -> None:
    """Raise unless the host can mute, unmute or ban the member in their channel.

    Features.md 7 to 9: the host acts on the other speakers, never on themselves.
    """
    if member_id == channel.host_id:
        raise CannotModerateHost
