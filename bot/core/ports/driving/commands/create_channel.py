"""Command port for feature 1: creating a channel for a member who joined a trigger channel."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class CreateChannelRequest:
    guild_id: int
    member_id: int
    member_name: str
    """The member's name in the server. The channel is named after them until they choose a name."""
    trigger_channel_id: int
    """The trigger channel the member joined. The new channel goes into its category."""


@dataclass(frozen=True)
class CreatedChannel:
    channel_id: int
    deadline: datetime
    """When the channel is deleted, unless its host starts the conversation before then."""


class CreateChannelUseCase(ABC):
    @abstractmethod
    async def execute(self, request: CreateChannelRequest) -> CreatedChannel:
        """Create a channel named after the member, make them its host, and move them in.

        Raises NotInTriggerChannel unless trigger_channel_id is one of the trigger
        channels and the member is in it, and AlreadyHostsChannel if the member
        hosts a channel that still has people in it (a member hosts one channel
        at a time). Raises TryAgainLater, before creating anything, while Discord
        refuses to create more channels in the server. Whatever goes wrong, no
        empty channel is left behind.

        The host then has SETUP_TIME_LIMIT to start the conversation with
        StartConversation; HandleDeadline deletes the channel if they have not.
        """
