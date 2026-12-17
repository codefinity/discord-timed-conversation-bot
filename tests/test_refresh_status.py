"""Feature 3: the minutes that have passed, out of all of them, in front of the topic, in the channel's status."""

import asyncio
from datetime import timedelta

import pytest

from bot.core.domain.errors import TryAgainLater
from bot.core.domain.temp_channel import (
    DURATION_CHOICES,
    EXTENSION_TIME,
    TOPIC_MAX_LENGTH,
    Phase,
    progress_status,
    time_up_status,
)
from bot.core.ports.driving.commands.conversation import (
    HostActionRequest,
    StartConversationRequest,
)
from bot.core.use_cases.commands.extend_conversation import ExtendConversation
from bot.core.use_cases.commands.handle_deadline import HandleDeadline
from bot.core.use_cases.commands.refresh_status import RefreshStatus
from bot.core.use_cases.commands.start_conversation import StartConversation
from tests.fakes import CHANNEL_ID, HOST_ID, NOW, open_channel

DEADLINE = NOW + timedelta(minutes=30)


def refresh(platform, repository, clock):
    use_case = RefreshStatus(platform=platform, repository=repository, clock=clock)
    return asyncio.run(use_case.execute(CHANNEL_ID))


def status(platform):
    return platform.channels[CHANNEL_ID].get("status")


@pytest.mark.parametrize("minutes", DURATION_CHOICES)
def test_shows_the_minutes_passed_out_of_all_of_them_in_front_of_the_topic(
    platform, repository, clock, minutes
):
    open_channel(
        platform,
        repository,
        phase=Phase.RUNNING,
        deadline=NOW + timedelta(minutes=minutes),
        duration_minutes=minutes,
    )

    next_change = refresh(platform, repository, clock)

    assert status(platform) == f"⏳ 0/{minutes} min · Dune"
    assert next_change == NOW + timedelta(minutes=1)  # when it goes up to 1


@pytest.mark.parametrize(
    ("time_left", "shown", "next_change_in"),
    [
        (timedelta(minutes=29, seconds=30), 0, timedelta(seconds=30)),  # a minute not yet passed
        (timedelta(minutes=29), 1, timedelta(minutes=1)),
        (timedelta(minutes=17, seconds=45), 12, timedelta(seconds=45)),
        (timedelta(minutes=2), 28, timedelta(minutes=1)),
    ],
)
def test_the_status_changes_as_each_whole_minute_passes(
    platform, repository, clock, time_left, shown, next_change_in
):
    open_channel(platform, repository, phase=Phase.RUNNING, deadline=DEADLINE)
    clock.current = DEADLINE - time_left

    next_change = refresh(platform, repository, clock)

    assert status(platform) == f"⏳ {shown}/30 min · Dune"
    assert next_change == clock.current + next_change_in


@pytest.mark.parametrize("time_left", [timedelta(minutes=1), timedelta(seconds=10)])
def test_the_last_minute_is_left_until_the_deadline(platform, repository, clock, time_left):
    open_channel(platform, repository, phase=Phase.RUNNING, deadline=DEADLINE)
    clock.current = DEADLINE - time_left

    # The deadline itself is HandleDeadline's: it says what comes next.
    assert refresh(platform, repository, clock) is None
    assert status(platform) == "⏳ 29/30 min · Dune"


@pytest.mark.parametrize(
    ("time_left", "shown", "next_change_in"),
    [
        (timedelta(minutes=5), "30/35", timedelta(minutes=1)),  # the host just took it
        (timedelta(minutes=3, seconds=20), "31/35", timedelta(seconds=20)),
        (timedelta(seconds=40), "34/35", None),
    ],
)
def test_the_extra_time_adds_to_the_total_and_counts_on_from_the_length_chosen(
    platform, repository, clock, time_left, shown, next_change_in
):
    deadline = NOW + EXTENSION_TIME
    open_channel(platform, repository, phase=Phase.EXTENDED, deadline=deadline)
    clock.current = deadline - time_left

    next_change = refresh(platform, repository, clock)

    assert status(platform) == f"⏳ {shown} min · Dune"
    assert next_change == (None if next_change_in is None else clock.current + next_change_in)


def test_says_the_time_is_up_while_the_extra_time_is_offered(platform, repository, clock):
    open_channel(platform, repository, phase=Phase.TIME_UP, deadline=NOW + timedelta(minutes=1))

    assert refresh(platform, repository, clock) is None
    assert status(platform) == "⏰ Time's up · Dune"


def test_changes_nothing_once_the_deadline_has_passed(platform, repository, clock):
    open_channel(platform, repository, phase=Phase.RUNNING, deadline=DEADLINE)
    clock.current = DEADLINE

    assert refresh(platform, repository, clock) is None
    assert platform.statuses == []


@pytest.mark.parametrize("phase", [Phase.SETUP, Phase.CLOSING])
def test_changes_nothing_before_the_conversation_or_while_the_channel_is_deleted(
    platform, repository, clock, phase
):
    open_channel(platform, repository, phase=phase, deadline=DEADLINE)
    assert refresh(platform, repository, clock) is None
    assert platform.statuses == []


def test_changes_nothing_once_the_channel_has_ended(platform, repository, clock):
    open_channel(platform, repository, phase=Phase.RUNNING, deadline=DEADLINE)
    repository.ended.append(CHANNEL_ID)
    assert refresh(platform, repository, clock) is None
    assert platform.statuses == []


def test_passes_on_discords_refusal(platform, repository, clock):
    open_channel(platform, repository, phase=Phase.RUNNING, deadline=DEADLINE)
    platform.rate_limited = True
    with pytest.raises(TryAgainLater):
        refresh(platform, repository, clock)


def test_the_longest_topic_fits_discords_limit_of_500_characters():
    topic = "x" * TOPIC_MAX_LENGTH
    longest_total = max(DURATION_CHOICES) + EXTENSION_TIME // timedelta(minutes=1)
    lengths = [len(progress_status(topic, longest_total - 1, longest_total)), len(time_up_status(topic))]
    assert max(lengths) == 500


def test_what_the_channel_list_shows_through_a_conversation(platform, repository, clock):
    open_channel(platform, repository)  # waiting for the host to start
    shown = lambda: (platform.channels[CHANNEL_ID]["name"], status(platform))  # noqa: E731

    clock.advance(seconds=20)
    asyncio.run(
        StartConversation(platform=platform, repository=repository, clock=clock).execute(
            StartConversationRequest(
                channel_id=CHANNEL_ID, actor_id=HOST_ID, name="Book club", topic="Dune", duration_minutes=20
            )
        )
    )
    refresh(platform, repository, clock)
    assert shown() == ("⏱️Book club", "⏳ 0/20 min · Dune")

    clock.advance(minutes=12, seconds=30)
    refresh(platform, repository, clock)
    assert shown() == ("⏱️Book club", "⏳ 12/20 min · Dune")

    clock.advance(minutes=7, seconds=30)  # the 20 minutes are up
    asyncio.run(HandleDeadline(platform=platform, repository=repository, clock=clock).execute(CHANNEL_ID))
    refresh(platform, repository, clock)
    assert shown() == ("⏱️Book club", "⏰ Time's up · Dune")

    clock.advance(seconds=15)
    asyncio.run(
        ExtendConversation(repository=repository, clock=clock).execute(
            HostActionRequest(channel_id=CHANNEL_ID, actor_id=HOST_ID)
        )
    )
    refresh(platform, repository, clock)
    assert shown() == ("⏱️Book club", "⏳ 20/25 min · Dune")

    clock.advance(minutes=4, seconds=30)
    refresh(platform, repository, clock)
    assert shown() == ("⏱️Book club", "⏳ 24/25 min · Dune")
