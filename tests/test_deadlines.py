"""Features 2, 5 and 6: what happens when each of a channel's deadlines passes."""

import asyncio
from datetime import timedelta

import pytest

from bot.core.domain.temp_channel import Phase
from bot.core.ports.driving.commands.conversation import HostActionRequest, StartConversationRequest
from bot.core.ports.driving.commands.create_channel import CreateChannelRequest
from bot.core.ports.driving.commands.housekeeping import OfferExtension, WaitUntil
from bot.core.ports.driving.queries.conversation import OpenChannel
from bot.core.use_cases.commands.create_channel import CreateChannel
from bot.core.use_cases.commands.extend_conversation import ExtendConversation
from bot.core.use_cases.commands.handle_deadline import HandleDeadline
from bot.core.use_cases.commands.start_conversation import StartConversation
from bot.core.use_cases.queries.list_open_channels import ListOpenChannels
from tests.fakes import CHANNEL_ID, GUEST_ID, GUILD_ID, HOST_ID, NOW, TRIGGER_ID, open_channel

DEADLINE = NOW + timedelta(minutes=2)


def handle(platform, repository, clock, channel_id=CHANNEL_ID):
    use_case = HandleDeadline(platform=platform, repository=repository, clock=clock)
    return asyncio.run(use_case.execute(channel_id))


def assert_closed(platform, repository):
    assert platform.deleted == [CHANNEL_ID] and repository.ended == [CHANNEL_ID]
    assert GUEST_ID not in platform.voice  # deleting the channel disconnected everyone


def assert_kept(platform, repository):
    assert platform.deleted == [] and repository.ended == []


@pytest.mark.parametrize("phase", [Phase.SETUP, Phase.RUNNING, Phase.TIME_UP, Phase.EXTENDED])
def test_nothing_happens_before_the_deadline(platform, repository, clock, phase):
    open_channel(platform, repository, phase=phase, deadline=DEADLINE)
    clock.advance(minutes=1, seconds=59)

    assert handle(platform, repository, clock) == WaitUntil(DEADLINE)
    assert_kept(platform, repository)
    assert repository.channels[CHANNEL_ID].phase is phase


def test_a_channel_whose_conversation_was_not_started_in_2_minutes_is_deleted(
    platform, repository, clock
):
    open_channel(platform, repository, phase=Phase.SETUP, deadline=DEADLINE)
    clock.advance(minutes=2)

    assert handle(platform, repository, clock) is None
    assert_closed(platform, repository)


def test_when_the_conversations_time_is_up_the_host_is_offered_5_more_minutes(
    platform, repository, clock
):
    open_channel(platform, repository, phase=Phase.RUNNING, deadline=DEADLINE)
    clock.advance(minutes=2, seconds=3)

    outcome = handle(platform, repository, clock)

    # The offer lasts a minute, and the conversation goes on meanwhile.
    offer_ends = NOW + timedelta(minutes=3, seconds=3)
    assert outcome == OfferExtension(host_id=HOST_ID, deadline=offer_ends)
    saved = repository.channels[CHANNEL_ID]
    assert (saved.phase, saved.deadline) == (Phase.TIME_UP, offer_ends)
    assert_kept(platform, repository)


def test_the_channel_is_deleted_if_the_host_does_not_take_the_extra_time(platform, repository, clock):
    open_channel(platform, repository, phase=Phase.TIME_UP, deadline=DEADLINE)
    clock.advance(minutes=2)

    assert handle(platform, repository, clock) is None
    assert_closed(platform, repository)


def test_the_channel_is_deleted_when_the_extra_time_is_up(platform, repository, clock):
    open_channel(platform, repository, phase=Phase.EXTENDED, deadline=DEADLINE)
    clock.advance(minutes=2)

    assert handle(platform, repository, clock) is None
    assert_closed(platform, repository)


def test_a_channel_that_has_ended_is_left_alone(platform, repository, clock):
    open_channel(platform, repository, phase=Phase.RUNNING, deadline=DEADLINE)
    repository.ended.append(CHANNEL_ID)  # for example, everyone left
    clock.advance(minutes=5)

    assert handle(platform, repository, clock) is None
    assert platform.deleted == []


def test_a_failed_delete_leaves_the_channel_closing_and_is_tried_again(platform, repository, clock):
    open_channel(platform, repository, phase=Phase.EXTENDED, deadline=DEADLINE)
    clock.advance(minutes=2)
    platform.delete_error = RuntimeError("Discord is down")

    with pytest.raises(RuntimeError):
        handle(platform, repository, clock)
    assert repository.channels[CHANNEL_ID].phase is Phase.CLOSING
    assert repository.ended == []

    platform.delete_error = None
    assert handle(platform, repository, clock) is None
    assert_closed(platform, repository)


def test_the_host_taking_the_extra_time_as_the_offer_runs_out_keeps_the_channel(
    platform, repository, clock
):
    open_channel(platform, repository, phase=Phase.TIME_UP, deadline=DEADLINE)
    clock.advance(minutes=2)
    extended_until = NOW + timedelta(minutes=6, seconds=59)
    # The host's click is saved just before this use case moves the channel on.
    repository.before_advance = lambda: (
        repository.set_phase(CHANNEL_ID, Phase.EXTENDED, extended_until),
        setattr(repository, "before_advance", lambda: None),
    )

    assert handle(platform, repository, clock) == WaitUntil(extended_until)
    assert_kept(platform, repository)


# --- The whole life of a channel, as the client's timer sees it --------------------


def test_a_channel_from_creation_to_the_end_of_its_extra_time(platform, repository, clock):
    platform.voice[HOST_ID] = TRIGGER_ID
    created = asyncio.run(
        CreateChannel(
            platform=platform, repository=repository, clock=clock, trigger_channel_ids=frozenset({TRIGGER_ID})
        ).execute(
            CreateChannelRequest(guild_id=GUILD_ID, member_id=HOST_ID, member_name="Nikhil", trigger_channel_id=TRIGGER_ID)
        )
    )
    channel_id = created.channel_id
    assert created.deadline == NOW + timedelta(minutes=2)

    # The host starts a 20-minute conversation after 1 minute.
    clock.advance(minutes=1)
    started = asyncio.run(
        StartConversation(platform=platform, repository=repository, clock=clock).execute(
            StartConversationRequest(
                channel_id=channel_id, actor_id=HOST_ID, name="Book club", topic="Dune", duration_minutes=20
            )
        )
    )
    assert started.deadline == NOW + timedelta(minutes=21)

    # The setup timer wakes at the old deadline and is told to wait for the new one.
    clock.advance(minutes=1)
    assert handle(platform, repository, clock, channel_id) == WaitUntil(started.deadline)

    # The conversation's time is up: the host is offered 5 more minutes.
    clock.current = started.deadline
    offer = handle(platform, repository, clock, channel_id)
    assert offer == OfferExtension(host_id=HOST_ID, deadline=NOW + timedelta(minutes=22))

    # The host takes them 30 seconds later.
    clock.advance(seconds=30)
    extended_until = asyncio.run(
        ExtendConversation(repository=repository, clock=clock).execute(
            HostActionRequest(channel_id=channel_id, actor_id=HOST_ID)
        )
    )
    assert extended_until == NOW + timedelta(minutes=26, seconds=30)

    # The offer's timer wakes at the end of the offer, and waits for the extra time.
    clock.current = offer.deadline
    assert handle(platform, repository, clock, channel_id) == WaitUntil(extended_until)
    assert platform.deleted == []

    # The extra time is up: the channel is deleted.
    clock.current = extended_until
    assert handle(platform, repository, clock, channel_id) is None
    assert platform.deleted == [channel_id] and repository.ended == [channel_id]


# --- Restarting the timers ----------------------------------------------------------


def test_lists_every_open_channel_with_what_its_messages_show(platform, repository):
    open_channel(platform, repository, phase=Phase.RUNNING, deadline=DEADLINE)
    open_channel(platform, repository, channel_id=601, host_id=101, deadline=NOW)
    open_channel(platform, repository, channel_id=602, host_id=102)
    repository.ended.append(602)

    channels = asyncio.run(ListOpenChannels(repository=repository).execute())

    assert channels == [
        OpenChannel(CHANNEL_ID, HOST_ID, Phase.RUNNING, DEADLINE, duration_minutes=30, topic="Dune"),
        OpenChannel(601, 101, Phase.SETUP, NOW, duration_minutes=None, topic=None),
    ]
