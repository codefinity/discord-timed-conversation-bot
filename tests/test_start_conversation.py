"""Features 2 and 3: the host starts the conversation, with a name, a topic and a length,
within 2 minutes of the channel's creation."""

import asyncio
from datetime import timedelta

import pytest

from bot.core.domain.errors import (
    ConversationAlreadyStarted,
    InvalidChannelName,
    InvalidDuration,
    InvalidTopic,
    NotATempChannel,
    NotTheHost,
    SetupTimeUp,
)
from bot.core.domain.temp_channel import Phase
from bot.core.ports.driving.commands.conversation import (
    StartConversationRequest,
    StartedConversation,
)
from bot.core.ports.driving.queries.conversation import (
    ConversationSetup,
    GetConversationSetupRequest,
)
from bot.core.use_cases.commands.start_conversation import StartConversation
from bot.core.use_cases.queries.get_conversation_setup import GetConversationSetup
from tests.fakes import CHANNEL_ID, GUEST_ID, HOST_ID, NOW, open_channel


@pytest.fixture(autouse=True)
def channel(platform, repository):
    return open_channel(platform, repository)


def start(platform, repository, clock, *, name="Book club", topic="Dune", minutes=30, actor_id=HOST_ID):
    use_case = StartConversation(platform=platform, repository=repository, clock=clock)
    request = StartConversationRequest(
        channel_id=CHANNEL_ID, actor_id=actor_id, name=name, topic=topic, duration_minutes=minutes
    )
    return asyncio.run(use_case.execute(request))


def assert_not_started(platform, repository):
    assert repository.channels[CHANNEL_ID].phase is Phase.SETUP
    assert repository.channels[CHANNEL_ID].topic is None
    assert platform.renames == []


def test_names_the_channel_saves_its_topic_and_starts_the_conversation(platform, repository, clock):
    clock.advance(seconds=45)

    started = start(platform, repository, clock)

    deadline = NOW + timedelta(seconds=45, minutes=30)
    assert started == StartedConversation(
        name="⏱️Book club",
        topic="Dune",
        duration=timedelta(minutes=30),
        deadline=deadline,
    )
    assert platform.renames == [(CHANNEL_ID, "⏱️Book club")]
    saved = repository.channels[CHANNEL_ID]
    assert (saved.phase, saved.deadline, saved.duration_minutes, saved.topic) == (
        Phase.RUNNING,
        deadline,
        30,
        "Dune",
    )
    # The status, with the time left in front of the topic, is RefreshStatus's job.
    assert platform.statuses == []


@pytest.mark.parametrize("minutes", [20, 30, 40, 50])
def test_the_conversation_lasts_the_length_the_host_chose(platform, repository, clock, minutes):
    started = start(platform, repository, clock, minutes=minutes)
    assert started.deadline == NOW + timedelta(minutes=minutes)
    assert started.name == "⏱️Book club"  # the name doesn't give the length


@pytest.mark.parametrize("typed", ["⏱️Book club", "⏱ Book club", " ⏱️ Book club "])
def test_an_icon_the_host_typed_is_not_doubled(platform, repository, clock, typed):
    assert start(platform, repository, clock, name=typed).name == "⏱️Book club"


def test_the_longest_name_fits_discords_limit_of_100_characters(platform, repository, clock):
    started = start(platform, repository, clock, name="x" * 98)
    assert len(started.name) == 100


@pytest.mark.parametrize("minutes", [0, 10, 25, 60, -20])
def test_refuses_any_other_length(platform, repository, clock, minutes):
    with pytest.raises(InvalidDuration):
        start(platform, repository, clock, minutes=minutes)
    assert_not_started(platform, repository)


def test_the_name_and_topic_are_trimmed(platform, repository, clock):
    started = start(platform, repository, clock, name="  Book club ", topic="\n Dune  ")
    assert (started.name, started.topic) == ("⏱️Book club", "Dune")
    assert repository.channels[CHANNEL_ID].topic == "Dune"


def test_keeping_the_name_does_not_spend_one_of_discords_renames(platform, repository, clock):
    platform.channels[CHANNEL_ID]["name"] = "⏱️Book club"
    start(platform, repository, clock)
    assert platform.renames == []


@pytest.mark.parametrize("name", ["", "   ", "⏱️", "x" * 99])
def test_refuses_a_blank_or_too_long_name(platform, repository, clock, name):
    with pytest.raises(InvalidChannelName):
        start(platform, repository, clock, name=name)
    assert_not_started(platform, repository)


@pytest.mark.parametrize("topic", ["", "   ", "x" * 487])  # room is kept for the minutes passed
def test_refuses_a_blank_or_too_long_topic(platform, repository, clock, topic):
    with pytest.raises(InvalidTopic):
        start(platform, repository, clock, topic=topic)
    assert_not_started(platform, repository)


def test_only_the_host_can_start_the_conversation(platform, repository, clock):
    with pytest.raises(NotTheHost):
        start(platform, repository, clock, actor_id=GUEST_ID)
    assert_not_started(platform, repository)


def test_refuses_a_channel_the_bot_did_not_create(platform, repository, clock):
    repository.channels.clear()
    with pytest.raises(NotATempChannel):
        start(platform, repository, clock)


def test_refuses_a_channel_deleted_in_discord(platform, repository, clock):
    del platform.channels[CHANNEL_ID]
    with pytest.raises(NotATempChannel):
        start(platform, repository, clock)
    assert repository.channels[CHANNEL_ID].phase is Phase.SETUP


def test_refuses_once_the_2_minutes_are_up(platform, repository, clock):
    clock.advance(minutes=2)
    with pytest.raises(SetupTimeUp):
        start(platform, repository, clock)
    assert_not_started(platform, repository)


def test_refuses_to_start_the_conversation_twice(platform, repository, clock):
    start(platform, repository, clock, minutes=20)
    with pytest.raises(ConversationAlreadyStarted):
        start(platform, repository, clock, name="Other", minutes=50)
    assert repository.channels[CHANNEL_ID].duration_minutes == 20


def test_refuses_if_the_setup_time_runs_out_while_the_popup_is_handled(platform, repository, clock):
    # HandleDeadline marks the channel CLOSING just before this use case does.
    repository.before_advance = lambda: repository.set_phase(CHANNEL_ID, Phase.CLOSING, NOW)

    with pytest.raises(SetupTimeUp):
        start(platform, repository, clock)

    assert platform.renames == []


def test_refuses_if_a_second_popup_starts_it_first(platform, repository, clock):
    repository.before_advance = lambda: repository.set_phase(
        CHANNEL_ID, Phase.RUNNING, NOW + timedelta(minutes=40)
    )

    with pytest.raises(ConversationAlreadyStarted):
        start(platform, repository, clock)

    assert platform.renames == []


def test_the_conversation_starts_even_if_discord_refuses_the_rename(platform, repository, clock):
    platform.rate_limited = True

    started = start(platform, repository, clock)

    assert started.discord_updated is False
    assert repository.channels[CHANNEL_ID].phase is Phase.RUNNING
    assert repository.channels[CHANNEL_ID].topic == "Dune"
    assert platform.channels[CHANNEL_ID]["name"] == "Nikhil's Channel"


# --- What the popup offers -----------------------------------------------------------


def setup(repository, clock, actor_id=HOST_ID):
    use_case = GetConversationSetup(repository=repository, clock=clock)
    return asyncio.run(use_case.execute(GetConversationSetupRequest(channel_id=CHANNEL_ID, actor_id=actor_id)))


def test_the_popup_offers_20_30_40_and_50_minutes(repository, clock):
    assert setup(repository, clock) == ConversationSetup(
        channel_id=CHANNEL_ID,
        deadline=NOW + timedelta(minutes=2),
        duration_choices=(20, 30, 40, 50),
    )


def test_the_popup_is_refused_to_guests(repository, clock):
    with pytest.raises(NotTheHost):
        setup(repository, clock, actor_id=GUEST_ID)


def test_the_popup_is_refused_once_the_2_minutes_are_up(repository, clock):
    clock.advance(minutes=2, seconds=1)
    with pytest.raises(SetupTimeUp):
        setup(repository, clock)


def test_the_popup_is_refused_once_the_conversation_has_started(platform, repository, clock):
    start(platform, repository, clock)
    with pytest.raises(ConversationAlreadyStarted):
        setup(repository, clock)
