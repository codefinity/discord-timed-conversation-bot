"""The client's timer for each channel: it follows the deadlines the core gives it."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from bot.adapters.driving.discord import client as client_module
from bot.adapters.driving.discord.client import DEADLINE_ATTEMPTS, TimedConversationClient
from bot.core.ports.driving.commands.housekeeping import OfferExtension, WaitUntil

NOW = datetime(2026, 12, 17, 18, 0, tzinfo=UTC)
CHANNEL_ID = 600


class ScriptedDeadlines:
    """HandleDeadline answering from a script: each entry is an outcome, or an exception to raise."""

    def __init__(self, *script) -> None:
        self.script = list(script)
        self.called_at: list[datetime] = []

    async def execute(self, channel_id):
        self.called_at.append(client_module.discord.utils.utcnow())
        outcome = self.script.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def clock(monkeypatch):
    """A simulated clock: sleeping moves it on at once."""
    now = [NOW]

    async def sleep(seconds):
        now[0] += timedelta(seconds=seconds)

    monkeypatch.setattr(client_module.discord.utils, "utcnow", lambda: now[0])
    monkeypatch.setattr(client_module.asyncio, "sleep", sleep)
    return now


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(client_module, "refuse_early_only_when_exhausted", lambda: None)
    return TimedConversationClient(trigger_channel_ids=frozenset())


@pytest.fixture
def recording_client(client):
    """A client whose offers of extra time and status refreshes are only recorded."""
    client.offers = []
    client.status_watched = []

    async def offer_extension(channel_id, host_id, deadline):
        client.offers.append((channel_id, host_id, deadline))

    client._offer_extension = offer_extension
    client.watch_status = client.status_watched.append
    return client


def follow(client, deadlines, first_deadline):
    client.use_cases = SimpleNamespace(handle_deadline=deadlines)
    asyncio.run(client._follow_deadlines(CHANNEL_ID, first_deadline))


def test_follows_each_deadline_offers_extra_time_and_stops_when_the_channel_ends(recording_client, clock):
    client = recording_client
    setup_ends = NOW + timedelta(minutes=2)
    conversation_ends = NOW + timedelta(minutes=21)
    offer_ends = conversation_ends + timedelta(minutes=1)
    extra_time_ends = conversation_ends + timedelta(minutes=5, seconds=30)
    deadlines = ScriptedDeadlines(
        WaitUntil(conversation_ends),  # the host started the conversation
        OfferExtension(host_id=100, deadline=offer_ends),
        WaitUntil(extra_time_ends),  # the host took the extra time
        None,  # the channel was deleted
    )

    follow(client, deadlines, setup_ends)

    assert deadlines.called_at == [setup_ends, conversation_ends, offer_ends, extra_time_ends]
    assert client.offers == [(CHANNEL_ID, 100, offer_ends)]
    # When the time is up, the status says so.
    assert client.status_watched == [CHANNEL_ID]


def test_a_deadline_that_has_passed_is_acted_on_at_once(recording_client, clock):
    client = recording_client
    deadlines = ScriptedDeadlines(None)
    follow(client, deadlines, NOW - timedelta(hours=1))  # passed while the bot was offline
    assert deadlines.called_at == [NOW]


def test_a_failure_is_tried_again_after_30_seconds(recording_client, clock):
    client = recording_client
    deadline = NOW + timedelta(minutes=1)
    deadlines = ScriptedDeadlines(RuntimeError("Discord is down"), None)

    follow(client, deadlines, deadline)

    assert deadlines.called_at == [deadline, deadline + timedelta(seconds=30)]


def test_the_timer_gives_up_after_5_failures_in_a_row(recording_client, clock):
    client = recording_client
    deadlines = ScriptedDeadlines(*[RuntimeError("Missing Access")] * DEADLINE_ATTEMPTS)
    follow(client, deadlines, NOW)
    assert len(deadlines.called_at) == DEADLINE_ATTEMPTS


def test_a_channel_gets_one_timer_even_if_on_ready_runs_again(client):
    started = []

    async def follow_deadlines(channel_id, deadline):
        started.append(channel_id)
        await asyncio.Event().wait()  # waits until cancelled

    client._follow_deadlines = follow_deadlines

    async def scenario():
        client._watch_deadlines(CHANNEL_ID, NOW)
        client._watch_deadlines(CHANNEL_ID, NOW)  # a reconnect lists the channel again
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        for task in client._timers.values():
            task.cancel()

    asyncio.run(scenario())
    assert started == [CHANNEL_ID]


# --- The time left in the channel's status -------------------------------------------


def follow_status(client, refreshes):
    client.use_cases = SimpleNamespace(refresh_status=refreshes)
    asyncio.run(client._follow_status(CHANNEL_ID))


def test_the_status_is_refreshed_each_time_the_core_says_it_changes(client, clock):
    refreshes = ScriptedDeadlines(
        NOW + timedelta(seconds=30),
        NOW + timedelta(minutes=1, seconds=30),
        None,  # the last minute: nothing changes until the deadline
    )

    follow_status(client, refreshes)

    assert refreshes.called_at == [NOW, NOW + timedelta(seconds=30), NOW + timedelta(minutes=1, seconds=30)]


def test_a_status_that_could_not_be_set_is_tried_again_a_minute_later(client, clock):
    refreshes = ScriptedDeadlines(RuntimeError("Discord is down"), None)
    follow_status(client, refreshes)
    assert refreshes.called_at == [NOW, NOW + timedelta(minutes=1)]


def test_the_status_loop_gives_up_after_5_failures_in_a_row(client, clock):
    refreshes = ScriptedDeadlines(*[RuntimeError("Missing Access")] * client_module.STATUS_ATTEMPTS)
    follow_status(client, refreshes)
    assert len(refreshes.called_at) == client_module.STATUS_ATTEMPTS


def test_watching_the_status_again_replaces_the_loop_so_it_changes_at_once(client):
    refreshed = []

    async def refresh(channel_id):
        refreshed.append(channel_id)
        return client_module.discord.utils.utcnow() + timedelta(hours=1)  # then sleeps

    client.use_cases = SimpleNamespace(refresh_status=SimpleNamespace(execute=refresh))

    async def scenario():
        client.watch_status(CHANNEL_ID)
        await asyncio.sleep(0)
        first = client._status_loops[CHANNEL_ID]
        client.watch_status(CHANNEL_ID)  # for example, the host took the extra time
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert first.cancelled()
        client._status_loops[CHANNEL_ID].cancel()

    asyncio.run(scenario())
    assert refreshed == [CHANNEL_ID, CHANNEL_ID]
