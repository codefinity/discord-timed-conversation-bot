"""Query ports: what the setup popup shows, and the open channels the bot must look after."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from bot.core.domain.temp_channel import Phase


@dataclass(frozen=True)
class GetConversationSetupRequest:
    channel_id: int
    actor_id: int


@dataclass(frozen=True)
class ConversationSetup:
    """What the Start Timed Conversation popup offers."""

    channel_id: int
    deadline: datetime
    """When the channel is deleted unless the conversation has started."""
    duration_choices: tuple[int, ...]
    """The conversation lengths the host can choose from, in minutes."""


@dataclass(frozen=True)
class OpenChannel:
    """An open channel: what the bot needs to watch its deadline and show its messages again."""

    channel_id: int
    host_id: int
    phase: Phase
    deadline: datetime
    """When the current phase ends."""
    duration_minutes: int | None
    """The conversation length the host chose, once they have started it."""
    topic: str | None


class GetConversationSetupUseCase(ABC):
    @abstractmethod
    async def execute(self, request: GetConversationSetupRequest) -> ConversationSetup:
        """Return what the setup popup offers, if the actor can start the conversation now.

        Raises the errors StartConversation would raise before it looks at the
        host's input (NotATempChannel, NotTheHost, ConversationAlreadyStarted,
        SetupTimeUp), so the UI can refuse before opening the popup.
        """


class ListOpenChannelsUseCase(ABC):
    @abstractmethod
    async def execute(self) -> list[OpenChannel]:
        """Return every open channel, to watch its deadline and show its messages again after the bot starts."""
