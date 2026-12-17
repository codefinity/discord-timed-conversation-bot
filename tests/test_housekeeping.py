"""Ending a channel early, deleting empty channels, and keeping Discord and the database in step."""

import asyncio

import pytest

from bot.core.domain.errors import NotATempChannel, NotTheHost
from bot.core.domain.temp_channel import Phase
from bot.core.ports.driving.commands.conversation import HostActionRequest
from bot.core.use_cases.commands.close_empty_channel import CloseEmptyChannel
from bot.core.use_cases.commands.end_channel import EndChannel
from bot.core.use_cases.commands.end_deleted_channel import EndDeletedChannel
from bot.core.use_cases.commands.reconcile import Reconcile
from bot.core.use_cases.commands.sync_server_mute import SyncServerMute
from tests.fakes import CHANNEL_ID, GUEST_ID, HOST_ID, open_channel

# --- The End buttons ---------------------------------------------------------------


def end(platform, repository, actor_id=HOST_ID):
    use_case = EndChannel(platform=platform, repository=repository)
    asyncio.run(use_case.execute(HostActionRequest(channel_id=CHANNEL_ID, actor_id=actor_id)))


@pytest.mark.parametrize("phase", [Phase.SETUP, Phase.RUNNING, Phase.TIME_UP, Phase.EXTENDED])
def test_the_host_can_end_the_channel_at_any_time(platform, repository, phase):
    open_channel(platform, repository, phase=phase)

    end(platform, repository)

    assert platform.deleted == [CHANNEL_ID] and repository.ended == [CHANNEL_ID]
    assert platform.voice == {}


def test_only_the_host_can_end_the_channel(platform, repository):
    open_channel(platform, repository)
    with pytest.raises(NotTheHost):
        end(platform, repository, actor_id=GUEST_ID)
    assert platform.deleted == []


def test_an_ended_channel_cannot_be_ended_again(platform, repository):
    open_channel(platform, repository)
    end(platform, repository)
    with pytest.raises(NotATempChannel):
        end(platform, repository)


# --- Empty channels ---------------------------------------------------------------


def close_empty(platform, repository, channel_id=CHANNEL_ID):
    asyncio.run(CloseEmptyChannel(platform=platform, repository=repository).execute(channel_id))


def test_a_channel_is_deleted_when_the_last_member_leaves(platform, repository):
    open_channel(platform, repository, phase=Phase.RUNNING, members=())
    close_empty(platform, repository)
    assert platform.deleted == [CHANNEL_ID] and repository.ended == [CHANNEL_ID]


def test_a_channel_with_someone_in_it_is_kept(platform, repository):
    open_channel(platform, repository, members=(GUEST_ID,))
    close_empty(platform, repository)
    assert platform.deleted == [] and repository.ended == []


def test_channels_the_bot_did_not_create_are_left_alone(platform, repository):
    platform.channels[999] = {"name": "General"}
    close_empty(platform, repository, channel_id=999)
    assert platform.deleted == []


def test_a_channel_already_gone_from_discord_only_has_its_end_recorded(platform, repository):
    open_channel(platform, repository, members=())
    del platform.channels[CHANNEL_ID]
    close_empty(platform, repository)
    assert platform.deleted == [] and repository.ended == [CHANNEL_ID]


# --- Channels deleted by hand, and restarts ---------------------------------------


def reconcile(platform, repository):
    use_case = Reconcile(
        repository=repository,
        close_empty_channel=CloseEmptyChannel(platform=platform, repository=repository),
        sync_server_mute=SyncServerMute(platform=platform, repository=repository),
    )
    asyncio.run(use_case.execute())


def test_a_channel_deleted_by_an_admin_has_its_end_recorded(platform, repository):
    open_channel(platform, repository)
    asyncio.run(EndDeletedChannel(repository=repository).execute(CHANNEL_ID))
    assert repository.ended == [CHANNEL_ID]


def test_reconcile_closes_channels_that_emptied_or_vanished_while_the_bot_was_offline(
    platform, repository
):
    open_channel(platform, repository, channel_id=600, host_id=100, members=())  # emptied
    open_channel(platform, repository, channel_id=601, host_id=101, members=())
    del platform.channels[601]  # deleted
    open_channel(platform, repository, channel_id=602, host_id=102, members=(102,))  # still in use

    reconcile(platform, repository)

    assert platform.deleted == [600]
    assert repository.ended == [600, 601]
