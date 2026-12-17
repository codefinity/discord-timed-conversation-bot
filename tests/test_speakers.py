"""Features 7 to 9: the host mutes, unmutes and bans speakers in their channel."""

import asyncio

import pytest

from bot.core.domain.errors import CannotModerateHost, NotATempChannel, NotTheHost, TryAgainLater
from bot.core.domain.temp_channel import Phase
from bot.core.ports.driving.commands.conversation import HostActionRequest
from bot.core.ports.driving.commands.speakers import SpeakerRequest
from bot.core.ports.driving.queries.speakers import GetSpeakersRequest, Speakers
from bot.core.use_cases.commands.ban_speaker import BanSpeaker
from bot.core.use_cases.commands.close_empty_channel import CloseEmptyChannel
from bot.core.use_cases.commands.end_channel import EndChannel
from bot.core.use_cases.commands.handle_deadline import HandleDeadline
from bot.core.use_cases.commands.mute_speaker import MuteSpeaker
from bot.core.use_cases.commands.reconcile import Reconcile
from bot.core.use_cases.commands.sync_server_mute import SyncServerMute
from bot.core.use_cases.commands.unmute_speaker import UnmuteSpeaker
from bot.core.use_cases.queries.get_speakers import GetSpeakers
from tests.fakes import (
    CHANNEL_ID,
    GUEST_ID,
    GUILD_ID,
    HOST_ID,
    NOW,
    OTHER_CHANNEL_ID,
    OTHER_GUEST_ID,
    open_channel,
)


@pytest.fixture
def channel(platform, repository):
    """A conversation under way, with the host and two guests in it."""
    return open_channel(
        platform, repository, phase=Phase.RUNNING, members=(HOST_ID, GUEST_ID, OTHER_GUEST_ID)
    )


def act(use_case_class, platform, repository, member_id=GUEST_ID, actor_id=HOST_ID):
    use_case = use_case_class(platform=platform, repository=repository)
    request = SpeakerRequest(channel_id=CHANNEL_ID, actor_id=actor_id, member_id=member_id)
    asyncio.run(use_case.execute(request))


def mute(platform, repository, **kwargs):
    act(MuteSpeaker, platform, repository, **kwargs)


def unmute(platform, repository, **kwargs):
    act(UnmuteSpeaker, platform, repository, **kwargs)


def ban(platform, repository, **kwargs):
    act(BanSpeaker, platform, repository, **kwargs)


def move(platform, repository, member_id, channel_id):
    """A member joins another voice channel, or with None leaves voice, and the client tells the core."""
    platform.join(member_id, channel_id)
    use_case = SyncServerMute(platform=platform, repository=repository)
    asyncio.run(use_case.execute(GUILD_ID, member_id))


def reconcile(platform, repository):
    use_case = Reconcile(
        repository=repository,
        close_empty_channel=CloseEmptyChannel(platform=platform, repository=repository),
        sync_server_mute=SyncServerMute(platform=platform, repository=repository),
    )
    asyncio.run(use_case.execute())


def owes_unmute(repository, member_id=GUEST_ID):
    return (GUILD_ID, member_id) in repository.server_mutes


# --- Feature 7: mute ---------------------------------------------------------------


@pytest.mark.parametrize("phase", [Phase.SETUP, Phase.RUNNING, Phase.TIME_UP, Phase.EXTENDED])
def test_the_host_mutes_a_speaker_at_once(platform, repository, phase):
    open_channel(platform, repository, phase=phase)

    mute(platform, repository)

    assert platform.server_muted == {GUEST_ID}
    assert repository.muted[CHANNEL_ID] == [GUEST_ID]
    assert owes_unmute(repository)  # the server mute must be lifted later


def test_muting_twice_is_harmless(platform, repository, channel):
    mute(platform, repository)
    mute(platform, repository)
    assert repository.muted[CHANNEL_ID] == [GUEST_ID]
    assert platform.server_muted == {GUEST_ID}


def test_a_muted_speaker_is_unmuted_when_they_go_to_another_channel(platform, repository, channel):
    mute(platform, repository)

    move(platform, repository, GUEST_ID, OTHER_CHANNEL_ID)

    assert platform.server_muted == set()  # a server mute would follow them
    assert not owes_unmute(repository)
    assert repository.muted[CHANNEL_ID] == [GUEST_ID]  # still muted here


def test_a_muted_speaker_who_comes_back_is_muted_again(platform, repository, channel):
    mute(platform, repository)
    move(platform, repository, GUEST_ID, OTHER_CHANNEL_ID)

    move(platform, repository, GUEST_ID, CHANNEL_ID)

    assert platform.server_muted == {GUEST_ID}
    assert owes_unmute(repository)


def test_a_speaker_who_disconnects_is_unmuted_when_they_next_join_voice(platform, repository, channel):
    mute(platform, repository)

    move(platform, repository, GUEST_ID, None)
    # Discord can't unmute a member who isn't connected to voice.
    assert platform.server_muted == {GUEST_ID}
    assert owes_unmute(repository)

    move(platform, repository, GUEST_ID, OTHER_CHANNEL_ID)
    assert platform.server_muted == set()
    assert not owes_unmute(repository)


def end_channel(platform, repository):
    end = EndChannel(platform=platform, repository=repository)
    asyncio.run(end.execute(HostActionRequest(channel_id=CHANNEL_ID, actor_id=HOST_ID)))


def test_speakers_are_unmuted_before_the_host_ends_the_channel(platform, repository, channel):
    mute(platform, repository)

    end_channel(platform, repository)

    # Deleting the channel disconnects them, after which Discord couldn't unmute them.
    assert platform.deleted == [CHANNEL_ID]
    assert platform.server_muted == set()
    assert not owes_unmute(repository)
    assert CHANNEL_ID not in repository.muted  # the channel's mutes end with it


@pytest.mark.parametrize("phase", [Phase.SETUP, Phase.TIME_UP, Phase.EXTENDED, Phase.CLOSING])
def test_speakers_are_unmuted_before_the_time_is_up_for_good(platform, repository, clock, phase):
    open_channel(platform, repository, phase=phase, deadline=NOW)
    mute(platform, repository)

    asyncio.run(HandleDeadline(platform=platform, repository=repository, clock=clock).execute(CHANNEL_ID))

    assert platform.deleted == [CHANNEL_ID]
    assert platform.server_muted == set()
    assert not owes_unmute(repository)


def test_the_channel_is_deleted_even_if_unmuting_fails(platform, repository, channel):
    mute(platform, repository)
    platform.mute_error = TryAgainLater(5.0)

    end_channel(platform, repository)

    assert platform.deleted == [CHANNEL_ID]
    assert owes_unmute(repository)

    # The speaker is unmuted when they next join voice.
    platform.mute_error = None
    move(platform, repository, GUEST_ID, OTHER_CHANNEL_ID)
    assert platform.server_muted == set()
    assert not owes_unmute(repository)


def test_a_speaker_who_left_is_muted_when_they_come_back(platform, repository):
    open_channel(platform, repository, phase=Phase.RUNNING, members=(HOST_ID,))
    platform.join(GUEST_ID, OTHER_CHANNEL_ID)

    mute(platform, repository)
    assert platform.server_muted == set()  # not muted elsewhere

    move(platform, repository, GUEST_ID, CHANNEL_ID)
    assert platform.server_muted == {GUEST_ID}


def test_a_moderators_server_mute_is_left_alone(platform, repository, channel):
    platform.server_muted.add(GUEST_ID)  # muted by a moderator

    mute(platform, repository)
    assert not owes_unmute(repository)  # the bot didn't mute them

    move(platform, repository, GUEST_ID, OTHER_CHANNEL_ID)
    assert platform.server_muted == {GUEST_ID}


def test_if_discord_refuses_the_mute_is_not_kept(platform, repository, channel):
    platform.mute_error = TryAgainLater(5.0)

    with pytest.raises(TryAgainLater):
        mute(platform, repository)

    assert repository.muted.get(CHANNEL_ID, []) == []
    # The speaker isn't muted later behind the host's back.
    platform.mute_error = None
    move(platform, repository, GUEST_ID, OTHER_CHANNEL_ID)
    move(platform, repository, GUEST_ID, CHANNEL_ID)
    assert platform.server_muted == set()
    assert not owes_unmute(repository)


# --- Feature 8: unmute -------------------------------------------------------------


def test_the_host_unmutes_a_speaker_at_once(platform, repository, channel):
    mute(platform, repository)

    unmute(platform, repository)

    assert platform.server_muted == set()
    assert repository.muted[CHANNEL_ID] == []
    assert not owes_unmute(repository)


def test_a_speaker_unmuted_while_away_is_not_muted_when_they_come_back(platform, repository, channel):
    mute(platform, repository)
    move(platform, repository, GUEST_ID, None)

    unmute(platform, repository)
    move(platform, repository, GUEST_ID, CHANNEL_ID)

    assert platform.server_muted == set()
    assert not owes_unmute(repository)


def test_unmuting_leaves_a_moderators_server_mute_alone(platform, repository, channel):
    platform.server_muted.add(GUEST_ID)
    mute(platform, repository)

    unmute(platform, repository)

    assert platform.server_muted == {GUEST_ID}


def test_unmuting_a_speaker_who_isnt_muted_is_harmless(platform, repository, channel):
    unmute(platform, repository)
    assert platform.server_muted == set()


# --- Feature 9: ban ----------------------------------------------------------------


def test_the_host_bans_a_speaker(platform, repository, channel):
    ban(platform, repository)

    assert platform.banned == {CHANNEL_ID: {GUEST_ID}}
    assert GUEST_ID not in platform.voice  # disconnected
    assert platform.voice[OTHER_GUEST_ID] == CHANNEL_ID  # the others stay


def test_a_muted_speaker_is_unmuted_before_being_disconnected(platform, repository, channel):
    mute(platform, repository)

    ban(platform, repository)

    # Discord can only unmute members who are connected, so it happens first.
    assert platform.server_muted == set()
    assert not owes_unmute(repository)
    assert repository.muted[CHANNEL_ID] == []
    assert GUEST_ID not in platform.voice


def test_a_ban_still_disconnects_the_speaker_if_unmuting_them_fails(platform, repository, channel):
    mute(platform, repository)
    platform.mute_error = TryAgainLater(5.0)

    ban(platform, repository)

    assert GUEST_ID not in platform.voice
    assert platform.banned == {CHANNEL_ID: {GUEST_ID}}
    assert owes_unmute(repository)  # lifted when they next join voice


def test_banning_a_speaker_who_left_stops_them_coming_back(platform, repository):
    open_channel(platform, repository, phase=Phase.RUNNING, members=(HOST_ID,))
    platform.join(GUEST_ID, OTHER_CHANNEL_ID)

    ban(platform, repository)

    assert platform.banned == {CHANNEL_ID: {GUEST_ID}}
    assert platform.voice[GUEST_ID] == OTHER_CHANNEL_ID  # not disconnected from elsewhere


# --- Who can do it -------------------------------------------------------------------


@pytest.mark.parametrize("action", [mute, unmute, ban])
def test_only_the_host_can_act_on_speakers(platform, repository, channel, action):
    with pytest.raises(NotTheHost):
        action(platform, repository, actor_id=GUEST_ID, member_id=OTHER_GUEST_ID)
    assert platform.server_muted == set() and platform.banned == {}
    assert platform.voice[OTHER_GUEST_ID] == CHANNEL_ID


@pytest.mark.parametrize("action", [mute, unmute, ban])
def test_the_host_cannot_act_on_themselves(platform, repository, channel, action):
    with pytest.raises(CannotModerateHost):
        action(platform, repository, member_id=HOST_ID)
    assert platform.server_muted == set() and platform.banned == {}
    assert platform.voice[HOST_ID] == CHANNEL_ID


@pytest.mark.parametrize("action", [mute, unmute, ban])
def test_only_in_a_channel_the_bot_created(platform, repository, action):
    with pytest.raises(NotATempChannel):
        action(platform, repository)


# --- The menus -----------------------------------------------------------------------


def speakers(platform, repository, actor_id=HOST_ID):
    use_case = GetSpeakers(platform=platform, repository=repository)
    return asyncio.run(use_case.execute(GetSpeakersRequest(channel_id=CHANNEL_ID, actor_id=actor_id)))


def test_lists_whom_the_host_can_mute_unmute_and_ban(platform, repository, channel):
    assert speakers(platform, repository) == Speakers(
        can_mute=(GUEST_ID, OTHER_GUEST_ID),
        can_unmute=(),
        can_ban=(GUEST_ID, OTHER_GUEST_ID),
    )

    mute(platform, repository, member_id=OTHER_GUEST_ID)
    assert speakers(platform, repository) == Speakers(
        can_mute=(GUEST_ID,),
        can_unmute=(OTHER_GUEST_ID,),
        can_ban=(GUEST_ID, OTHER_GUEST_ID),
    )

    # A muted speaker who left can still be unmuted, but not banned from the menu.
    move(platform, repository, OTHER_GUEST_ID, None)
    assert speakers(platform, repository) == Speakers(
        can_mute=(GUEST_ID,),
        can_unmute=(OTHER_GUEST_ID,),
        can_ban=(GUEST_ID,),
    )


def test_only_the_host_sees_the_menus(platform, repository, channel):
    with pytest.raises(NotTheHost):
        speakers(platform, repository, actor_id=GUEST_ID)


# --- After a restart -----------------------------------------------------------------


def test_reconcile_unmutes_speakers_who_left_while_the_bot_was_offline(platform, repository, channel):
    mute(platform, repository)
    platform.join(GUEST_ID, OTHER_CHANNEL_ID)  # the bot didn't see it

    reconcile(platform, repository)

    assert platform.server_muted == set()
    assert not owes_unmute(repository)


def test_reconcile_mutes_speakers_who_came_back_while_the_bot_was_offline(platform, repository, channel):
    mute(platform, repository)
    move(platform, repository, GUEST_ID, OTHER_CHANNEL_ID)
    platform.join(GUEST_ID, CHANNEL_ID)  # the bot didn't see it

    reconcile(platform, repository)

    assert platform.server_muted == {GUEST_ID}


def test_reconcile_unmutes_speakers_of_a_channel_that_emptied_while_the_bot_was_offline(
    platform, repository, channel
):
    mute(platform, repository)
    # Everyone left while the bot was offline; the guest is now elsewhere.
    platform.join(HOST_ID, None)
    platform.join(OTHER_GUEST_ID, None)
    platform.join(GUEST_ID, OTHER_CHANNEL_ID)

    reconcile(platform, repository)

    assert repository.ended == [CHANNEL_ID]
    assert platform.server_muted == set()
    assert not owes_unmute(repository)
