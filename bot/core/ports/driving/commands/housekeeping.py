"""Command ports for the work the bot does by itself, in response to a timer or a Discord event.

Acting on deadlines (features 2, 5 and 6), keeping the minutes that have
passed in the channel's status, keeping the server mutes the bot applies in
line with what hosts chose (features 7 to 9), deleting empty channels and
recording their end, and keeping Discord and the database in step.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class WaitUntil:
    """The channel's deadline has moved (for example, its host started the conversation). Call again then."""

    deadline: datetime


@dataclass(frozen=True)
class OfferExtension:
    """The conversation's time is up. Offer the host extra time, and call again when the offer ends."""

    host_id: int
    deadline: datetime


type DeadlineOutcome = WaitUntil | OfferExtension | None
"""What the caller does next. None: the channel has ended, so there is nothing more to wait for."""


class HandleDeadlineUseCase(ABC):
    @abstractmethod
    async def execute(self, channel_id: int) -> DeadlineOutcome:
        """Act on the channel's deadline, if it has passed.

        - Before the deadline: nothing changes, and the result says when it is.
        - When the conversation's time is up: the host is offered extra time,
          for EXTENSION_OFFER_TIME.
        - When the time to start the conversation, the offer or the extra time
          is up: the channel is deleted, which disconnects everyone in it, and
          its end recorded.

        If deleting the channel fails, the error is raised and the channel is
        left CLOSING: calling again tries again.
        """


class RefreshStatusUseCase(ABC):
    @abstractmethod
    async def execute(self, channel_id: int) -> datetime | None:
        """Show the minutes that have passed in front of the topic, in the channel's status, and say when they next change.

        - While the conversation or its extra time runs: "⏳ 12/30 min · <topic>",
          the whole minutes that have passed out of all of them, and the
          result is when the next minute has passed. Once the host has taken
          the extra time, the total includes it, and it starts from the
          length they chose: "⏳ 30/35 min · <topic>".
        - While the host is offered extra time: "⏰ Time's up · <topic>".

        Returns None when the status will not change until the host acts or
        a deadline passes: call again after StartConversation,
        ExtendConversation, and a HandleDeadline that offers extra time.
        Before the conversation has started, and once its time is up for good,
        it changes nothing.
        """


class SyncServerMuteUseCase(ABC):
    @abstractmethod
    async def execute(self, guild_id: int, member_id: int) -> None:
        """Server mute the member while they are in a channel whose host muted them, and lift it once they aren't.

        Call it whenever a member moves between voice channels, joins voice or
        leaves it. A server mute applies across the whole server and stays
        when the member leaves the channel, so the bot records each one it
        applies and lifts it once the member is connected anywhere else.
        Discord can only change the mute of a member connected to voice, so
        for a member who isn't, nothing happens until they connect again.
        A server mute the bot did not apply, such as a moderator's, is left alone.
        """


class CloseEmptyChannelUseCase(ABC):
    @abstractmethod
    async def execute(self, channel_id: int) -> None:
        """Delete the channel and record its end if it is a temporary channel with nobody in it.

        Call it whenever a member leaves a channel. If the channel no longer
        exists, only its end is recorded.
        """


class EndDeletedChannelUseCase(ABC):
    @abstractmethod
    async def execute(self, channel_id: int) -> None:
        """Record the end of a temporary channel that has been deleted, for example by an admin."""


class ReconcileUseCase(ABC):
    @abstractmethod
    async def execute(self) -> None:
        """Bring the database in line with Discord after the bot (re)connects.

        Records the end of channels deleted while the bot was offline, and
        deletes channels that emptied in that time. Then brings every server
        mute the bot holds or owes up to date (SyncServerMute), as members
        may have moved meanwhile. Deadlines that passed while it was offline
        are left to HandleDeadline (see ListOpenChannels).
        """
