"""Feature 5: once the conversation's time is up, the host can add 5 minutes, once."""

import asyncio
from datetime import timedelta

import pytest

from bot.core.domain.errors import (
    AlreadyExtended,
    ExtensionExpired,
    ExtensionNotOffered,
    NotATempChannel,
    NotTheHost,
)
from bot.core.domain.temp_channel import Phase
from bot.core.ports.driving.commands.conversation import HostActionRequest
from bot.core.use_cases.commands.extend_conversation import ExtendConversation
from tests.fakes import CHANNEL_ID, GUEST_ID, HOST_ID, NOW, open_channel

OFFER_ENDS = NOW + timedelta(minutes=1)


def extend(repository, clock, actor_id=HOST_ID):
    use_case = ExtendConversation(repository=repository, clock=clock)
    return asyncio.run(use_case.execute(HostActionRequest(channel_id=CHANNEL_ID, actor_id=actor_id)))


@pytest.fixture
def offered(platform, repository):
    return open_channel(platform, repository, phase=Phase.TIME_UP, deadline=OFFER_ENDS)


def test_the_host_gets_5_more_minutes_from_when_they_click(repository, clock, offered):
    clock.advance(seconds=20)

    deadline = extend(repository, clock)

    assert deadline == NOW + timedelta(minutes=5, seconds=20)
    saved = repository.channels[CHANNEL_ID]
    assert (saved.phase, saved.deadline) == (Phase.EXTENDED, deadline)


def test_the_host_can_take_them_until_the_last_moment_of_the_offer(repository, clock, offered):
    clock.advance(seconds=59.9)
    assert extend(repository, clock) == clock.now() + timedelta(minutes=5)


def test_the_offer_runs_out_after_a_minute(repository, clock, offered):
    clock.advance(minutes=1)
    with pytest.raises(ExtensionExpired):
        extend(repository, clock)
    assert repository.channels[CHANNEL_ID].phase is Phase.TIME_UP


def test_the_conversation_can_be_extended_only_once(repository, clock, offered):
    extend(repository, clock)
    with pytest.raises(AlreadyExtended):
        extend(repository, clock)


@pytest.mark.parametrize("phase", [Phase.SETUP, Phase.RUNNING])
def test_extra_time_is_only_offered_once_the_time_is_up(platform, repository, clock, phase):
    open_channel(platform, repository, phase=phase, deadline=NOW + timedelta(minutes=10))
    with pytest.raises(ExtensionNotOffered):
        extend(repository, clock)


def test_a_closing_channel_cannot_be_extended(platform, repository, clock):
    open_channel(platform, repository, phase=Phase.CLOSING, deadline=NOW)
    with pytest.raises(ExtensionExpired):
        extend(repository, clock)


def test_only_the_host_can_take_the_extra_time(repository, clock, offered):
    with pytest.raises(NotTheHost):
        extend(repository, clock, actor_id=GUEST_ID)
    assert repository.channels[CHANNEL_ID].phase is Phase.TIME_UP


def test_refuses_a_channel_the_bot_did_not_create(repository, clock):
    with pytest.raises(NotATempChannel):
        extend(repository, clock)


def test_refused_if_the_offer_runs_out_while_the_click_is_handled(repository, clock, offered):
    # HandleDeadline marks the channel CLOSING just before this use case extends it.
    repository.before_advance = lambda: repository.set_phase(CHANNEL_ID, Phase.CLOSING, OFFER_ENDS)

    with pytest.raises(ExtensionExpired):
        extend(repository, clock)
    assert repository.channels[CHANNEL_ID].phase is Phase.CLOSING
