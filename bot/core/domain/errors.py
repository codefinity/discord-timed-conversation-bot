"""Errors for requests the bot refuses because they break a business rule.

The Discord adapter turns each of these into a message for the member
(ui/messages.explain).
"""


class DomainError(Exception):
    """Base class for requests the bot refuses."""


class InvalidChannelName(DomainError):
    """The channel name is blank or too long."""


class InvalidTopic(DomainError):
    """The topic is blank or too long."""


class InvalidDuration(DomainError):
    """The conversation length is not one of DURATION_CHOICES."""


class NotInTriggerChannel(DomainError):
    """The member is not, or no longer, in the trigger channel they asked from."""


class AlreadyHostsChannel(DomainError):
    """The member already hosts a channel, and a member hosts only one at a time."""

    def __init__(self, channel_id: int) -> None:
        super().__init__(channel_id)
        self.channel_id = channel_id


class NotATempChannel(DomainError):
    """The channel is not an open channel created by the bot."""


class NotTheHost(DomainError):
    """Only the channel's host may do this."""


class ConversationAlreadyStarted(DomainError):
    """The host has already started the channel's conversation."""


class SetupTimeUp(DomainError):
    """The time to start the conversation has run out, so the channel is being deleted."""


class ExtensionNotOffered(DomainError):
    """Extra time is only offered once the conversation's time is up."""


class ExtensionExpired(DomainError):
    """The offer of extra time has run out, so the channel is being deleted."""


class AlreadyExtended(DomainError):
    """The conversation has already been extended, and can be extended only once."""


class CannotModerateHost(DomainError):
    """The host can't mute, unmute or ban themselves."""


class TryAgainLater(DomainError):
    """Discord is limiting how often this can be done. Driven adapters raise it."""

    def __init__(self, retry_after: float) -> None:
        super().__init__(retry_after)
        self.retry_after = retry_after
