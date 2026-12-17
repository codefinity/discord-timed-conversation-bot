"""Command ports for features 2, 3, 5 and 6: what the host does with their channel's conversation.

Every command here checks that the member who acted (the actor) hosts the
channel, and raises NotATempChannel or NotTheHost if not.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class HostActionRequest:
    channel_id: int
    actor_id: int


@dataclass(frozen=True)
class StartConversationRequest(HostActionRequest):
    name: str
    topic: str
    duration_minutes: int


@dataclass(frozen=True)
class StartedConversation:
    """What the conversation panel shows."""

    name: str
    """The channel's full name, such as "⏱️Book club"."""
    topic: str
    duration: timedelta
    deadline: datetime
    """When the conversation's time is up."""
    discord_updated: bool = True
    """False if Discord refused, for now, to rename the channel."""


class StartConversationUseCase(ABC):
    @abstractmethod
    async def execute(self, request: StartConversationRequest) -> StartedConversation:
        """Name the channel after the host's choice and the conversation's length, save the
        topic, and start the conversation's timer.

        Raises InvalidChannelName, InvalidTopic or InvalidDuration (all three
        are required), ConversationAlreadyStarted, or SetupTimeUp once
        SETUP_TIME_LIMIT has passed since the channel was created.

        The host answered in time once the timer has started, so the
        conversation goes ahead even if Discord then refuses the rename (it
        allows two every 10 minutes): discord_updated is then False.
        The topic reaches the channel's status through RefreshStatus.
        """


class ExtendConversationUseCase(ABC):
    @abstractmethod
    async def execute(self, request: HostActionRequest) -> datetime:
        """Give the conversation EXTENSION_TIME more, and return when that time is up.

        Only possible once the conversation's time is up, while the offer
        lasts (EXTENSION_OFFER_TIME), and only once. Raises
        ExtensionNotOffered, ExtensionExpired or AlreadyExtended otherwise.
        """


class EndChannelUseCase(ABC):
    @abstractmethod
    async def execute(self, request: HostActionRequest) -> None:
        """End the channel now: delete it, which disconnects everyone in it, and record its end."""
