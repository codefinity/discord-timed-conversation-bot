"""Command ports for features 7 to 9: the host mutes, unmutes and bans the other speakers in their channel.

Every command here checks that the member who acted (the actor) hosts the
channel, and raises NotATempChannel or NotTheHost if not, and
CannotModerateHost if the host names themselves.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from bot.core.ports.driving.commands.conversation import HostActionRequest


@dataclass(frozen=True)
class SpeakerRequest(HostActionRequest):
    member_id: int
    """The speaker the host acts on."""


class MuteSpeakerUseCase(ABC):
    @abstractmethod
    async def execute(self, request: SpeakerRequest) -> None:
        """Mute the speaker in the host's channel, at once.

        They stay muted in the channel, even if they leave and come back,
        until the host unmutes them or the channel ends. Elsewhere in the
        server they are not muted. If Discord refuses, the mute is not kept.
        """


class UnmuteSpeakerUseCase(ABC):
    @abstractmethod
    async def execute(self, request: SpeakerRequest) -> None:
        """Unmute a speaker the host muted, at once. A mute by a moderator is left alone."""


class BanSpeakerUseCase(ABC):
    @abstractmethod
    async def execute(self, request: SpeakerRequest) -> None:
        """Disconnect the speaker from the host's channel, and stop them from joining it again.

        The ban lasts until the channel ends. A speaker who was muted is
        unmuted first, as the server mute would otherwise follow them.
        """
