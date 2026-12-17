"""Feature 1 and 4: create a channel for a member who joins a trigger channel."""

import asyncio
from datetime import timedelta

import pytest

from bot.core.domain.errors import AlreadyHostsChannel, NotInTriggerChannel, TryAgainLater
from bot.core.domain.temp_channel import Phase, TempChannel
from bot.core.ports.driving.commands.create_channel import CreateChannelRequest, CreatedChannel
from bot.core.use_cases.commands.create_channel import CreateChannel
from tests.fakes import (
    CHANNEL_ID,
    GUEST_ID,
    GUILD_ID,
    HOST_ID,
    NOW,
    OTHER_TRIGGER_ID,
    TRIGGER_ID,
    open_channel,
)

MEMBER_ID = HOST_ID  # the member who creates the channel becomes its host


@pytest.fixture(autouse=True)
def member_in_trigger_channel(platform):
    platform.voice[MEMBER_ID] = TRIGGER_ID


def create(platform, repository, clock, member_name="Nikhil", trigger_channel_id=TRIGGER_ID):
    use_case = CreateChannel(
        platform=platform,
        repository=repository,
        clock=clock,
        trigger_channel_ids=frozenset({TRIGGER_ID, OTHER_TRIGGER_ID}),
    )
    request = CreateChannelRequest(
        guild_id=GUILD_ID,
        member_id=MEMBER_ID,
        member_name=member_name,
        trigger_channel_id=trigger_channel_id,
    )
    return asyncio.run(use_case.execute(request))


def test_creates_a_channel_named_after_the_member_for_5_people_and_moves_them_in(
    platform, repository, clock
):
    created = create(platform, repository, clock)

    assert created == CreatedChannel(channel_id=created.channel_id, deadline=NOW + timedelta(minutes=2))
    assert platform.created[created.channel_id] == {
        "guild_id": GUILD_ID,
        "name": "Nikhil's Channel",
        "user_limit": 5,
        "in_category_of": TRIGGER_ID,
    }
    assert repository.added == [
        TempChannel(
            channel_id=created.channel_id,
            guild_id=GUILD_ID,
            host_id=MEMBER_ID,
            name="Nikhil's Channel",
            phase=Phase.SETUP,
            deadline=NOW + timedelta(minutes=2),
        )
    ]
    assert platform.voice[MEMBER_ID] == created.channel_id
    assert platform.deleted == [] and repository.ended == []


def test_each_trigger_channel_creates_channels_in_its_own_category(platform, repository, clock):
    platform.voice[MEMBER_ID] = OTHER_TRIGGER_ID
    created = create(platform, repository, clock, trigger_channel_id=OTHER_TRIGGER_ID)
    assert platform.created[created.channel_id]["in_category_of"] == OTHER_TRIGGER_ID


@pytest.mark.parametrize(
    ("member_name", "channel_name"),
    [
        ("Nikhil", "Nikhil's Channel"),
        ("  Nikhil  ", "Nikhil's Channel"),
        ("x" * 120, "x" * 90 + "'s Channel"),  # Discord allows 100 characters
        ("   ", "Channel"),
    ],
)
def test_the_temporary_name_is_trimmed_cut_to_fit_and_never_blank(
    platform, repository, clock, member_name, channel_name
):
    created = create(platform, repository, clock, member_name=member_name)
    assert platform.created[created.channel_id]["name"] == channel_name


def test_refuses_a_channel_that_is_not_a_trigger_channel(platform, repository, clock):
    platform.voice[MEMBER_ID] = 999
    with pytest.raises(NotInTriggerChannel):
        create(platform, repository, clock, trigger_channel_id=999)
    assert platform.created == {}


def test_refuses_a_member_who_already_left_the_trigger_channel(platform, repository, clock):
    del platform.voice[MEMBER_ID]
    with pytest.raises(NotInTriggerChannel):
        create(platform, repository, clock)
    assert platform.created == {}


def test_a_member_hosts_one_channel_at_a_time(platform, repository, clock):
    open_channel(platform, repository, members=(GUEST_ID,))  # the host left; a guest stayed

    with pytest.raises(AlreadyHostsChannel) as refusal:
        create(platform, repository, clock)

    assert refusal.value.channel_id == CHANNEL_ID
    assert platform.created == {}


def test_an_empty_hosted_channel_is_closed_so_it_does_not_block_a_new_one(platform, repository, clock):
    open_channel(platform, repository, members=())

    created = create(platform, repository, clock)

    assert platform.deleted == [CHANNEL_ID] and repository.ended == [CHANNEL_ID]
    assert platform.voice[MEMBER_ID] == created.channel_id


def test_a_hosted_channel_that_no_longer_exists_only_has_its_end_recorded(platform, repository, clock):
    open_channel(platform, repository, members=())
    del platform.channels[CHANNEL_ID]  # deleted while the bot was offline

    create(platform, repository, clock)

    assert platform.deleted == [] and repository.ended == [CHANNEL_ID]


def test_passes_on_discords_limit_on_creating_channels_and_saves_nothing(platform, repository, clock):
    platform.create_error = TryAgainLater(59669.0)

    with pytest.raises(TryAgainLater) as refusal:
        create(platform, repository, clock)

    assert refusal.value.retry_after == 59669.0
    assert repository.added == []
    assert platform.voice[MEMBER_ID] == TRIGGER_ID


def test_deletes_the_channel_if_it_cannot_be_saved(platform, repository, clock):
    repository.add_error = RuntimeError("database is locked")

    with pytest.raises(RuntimeError):
        create(platform, repository, clock)

    assert platform.deleted == list(platform.created)
    assert platform.voice[MEMBER_ID] == TRIGGER_ID


def test_deletes_the_channel_if_the_member_leaves_while_it_is_created(platform, repository, clock):
    platform.after_create = lambda: platform.voice.pop(MEMBER_ID)

    with pytest.raises(NotInTriggerChannel):
        create(platform, repository, clock)

    [channel_id] = platform.created
    assert platform.deleted == [channel_id] and repository.ended == [channel_id]


def test_deletes_the_channel_if_moving_the_member_fails(platform, repository, clock):
    platform.move_error = RuntimeError("Discord is down")

    with pytest.raises(RuntimeError):
        create(platform, repository, clock)

    [channel_id] = platform.created
    assert platform.deleted == [channel_id] and repository.ended == [channel_id]
