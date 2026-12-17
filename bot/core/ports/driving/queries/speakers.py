"""Query port for features 7 to 9: whom the host can mute, unmute or ban."""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class GetSpeakersRequest:
    channel_id: int
    actor_id: int


@dataclass(frozen=True)
class Speakers:
    """The members the host can act on, by their IDs. The host is never among them."""

    can_mute: tuple[int, ...]
    """The members in the channel the host hasn't muted."""
    can_unmute: tuple[int, ...]
    """The members the host has muted, whether or not they are in the channel now."""
    can_ban: tuple[int, ...]
    """The members in the channel."""


class GetSpeakersUseCase(ABC):
    @abstractmethod
    async def execute(self, request: GetSpeakersRequest) -> Speakers:
        """Return whom the actor can mute, unmute or ban, if they host the channel.

        Raises NotATempChannel or NotTheHost, so the UI can refuse before
        showing a menu.
        """
