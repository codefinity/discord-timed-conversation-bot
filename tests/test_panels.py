"""The bot's messages stay at the bottom of each channel's chat, and come back after a restart."""

import asyncio
import itertools
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import discord
import pytest

from bot.adapters.driving.discord.ui import panels as panels_module
from bot.adapters.driving.discord.ui.panels import ChatPanels, Panel, PanelKind, delete_stale_messages
from bot.adapters.driving.discord.ui.restore import panels_for
from bot.core.domain.temp_channel import EXTENSION_OFFER_TIME, Phase
from bot.core.ports.driving.queries.conversation import OpenChannel

BOT_ID = 1
HOST_ID = 100
GUEST_ID = 200
CHANNEL_ID = 600
NOW = datetime(2026, 12, 17, 18, 0, tzinfo=UTC)
# Countdowns that have already run out, so that only the moving is tested here.
OVER = datetime(2000, 1, 1, tzinfo=UTC)

_ids = itertools.count(1000)


def not_found() -> discord.NotFound:
    return discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Message")


class FakeMessage:
    def __init__(self, channel, author_id, *, content=None, embed=None, allowed_mentions=None) -> None:
        self.id = next(_ids)
        self.channel = channel
        self.author = SimpleNamespace(id=author_id)
        self.content = content
        self.embed = embed
        self.allowed_mentions = allowed_mentions
        self.edits = 0

    async def edit(self, *, embed):
        if self not in self.channel.messages:
            raise not_found()
        self.embed = embed
        self.edits += 1

    async def delete(self):
        if self not in self.channel.messages:
            raise not_found()
        self.channel.messages.remove(self)


class FakeView:
    def stop(self) -> None:
        pass


class FakeChannel:
    """A channel's chat: its messages, oldest first."""

    id = CHANNEL_ID
    name = "⏱️Book club"

    def __init__(self) -> None:
        self.messages: list[FakeMessage] = []
        self.sent = 0

    async def send(self, *, content, embed, view, allowed_mentions):
        await asyncio.sleep(0)  # Lets other work run meanwhile, as a request to Discord would.
        message = FakeMessage(self, BOT_ID, content=content, embed=embed, allowed_mentions=allowed_mentions)
        self.messages.append(message)
        self.sent += 1
        return message

    def post(self, author_id=GUEST_ID) -> FakeMessage:
        """A member posts in the chat."""
        message = FakeMessage(self, author_id)
        self.messages.append(message)
        return message

    async def history(self, *, limit):
        for message in reversed(self.messages[-limit:]):
            yield message

    def titles(self) -> list[str | None]:
        """What the chat shows, oldest first: each of the bot's messages by its title, a member's as None."""
        return [message.embed.title if message.embed else None for message in self.messages]


def panel(kind: PanelKind, **kwargs) -> Panel:
    return Panel(
        kind=kind,
        draw=lambda now: discord.Embed(title=kind.value),
        view=FakeView,
        deadline=kwargs.pop("deadline", OVER),
        step=5,
        **kwargs,
    )


async def settle(chat: ChatPanels) -> None:
    """Wait until the scheduled moves and countdowns are done, or were stopped."""
    while pending := [task for task in chat._tasks if not task.done()]:
        await asyncio.gather(*pending, return_exceptions=True)


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr(panels_module, "BUMP_DELAY", 0)


def test_a_panel_is_posted_at_the_bottom_and_notifies_whom_it_mentions():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        channel.post()
        mentions = discord.AllowedMentions(users=[discord.Object(id=HOST_ID)])
        await chat.show(channel, panel(PanelKind.SETUP, content=f"<@{HOST_ID}>", mentions=mentions))
        return channel, chat

    channel, chat = asyncio.run(scenario())
    assert channel.titles() == [None, "setup"]
    assert [user.id for user in channel.messages[-1].allowed_mentions.users] == [HOST_ID]
    assert chat.tracks(CHANNEL_ID)


def test_new_messages_move_the_panels_below_them_in_order_without_notifying_again():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        mentions = discord.AllowedMentions(users=[discord.Object(id=HOST_ID)])
        await chat.show(channel, panel(PanelKind.CONVERSATION))
        await chat.show(channel, panel(PanelKind.OFFER, content=f"<@{HOST_ID}>", mentions=mentions))
        channel.post()
        channel.post()
        chat.bump_soon(CHANNEL_ID)
        await settle(chat)
        return channel

    channel = asyncio.run(scenario())
    assert channel.titles() == [None, None, "conversation", "offer"]  # the old copies are gone
    assert channel.messages[-1].content == f"<@{HOST_ID}>"
    assert channel.messages[-1].allowed_mentions.users is False  # nobody is notified twice


def test_a_burst_of_messages_moves_the_panels_once():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        await chat.show(channel, panel(PanelKind.CONVERSATION))
        for _ in range(3):
            channel.post()
            chat.bump_soon(CHANNEL_ID)
        await settle(chat)
        return channel

    channel = asyncio.run(scenario())
    assert channel.sent == 2  # posted, then moved once
    assert channel.titles() == [None, None, None, "conversation"]


def test_nothing_moves_in_a_channel_without_panels():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        channel.post()
        chat.bump_soon(CHANNEL_ID)
        await settle(chat)
        return channel

    assert asyncio.run(scenario()).sent == 0


def test_a_removed_panel_is_deleted_and_no_longer_moves():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        await chat.show(channel, panel(PanelKind.SETUP))
        removed = await chat.remove(CHANNEL_ID, PanelKind.SETUP)
        removed_again = await chat.remove(CHANNEL_ID, PanelKind.SETUP)
        channel.post()
        chat.bump_soon(CHANNEL_ID)
        await settle(chat)
        return channel, removed, removed_again

    channel, removed, removed_again = asyncio.run(scenario())
    assert (removed, removed_again) == (True, False)
    assert channel.titles() == [None]


def test_a_retired_panel_stays_where_it_is_and_scrolls_away():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        await chat.show(channel, panel(PanelKind.CONVERSATION))
        await chat.retire(CHANNEL_ID, PanelKind.CONVERSATION)
        await chat.show(channel, panel(PanelKind.EXTENSION))
        channel.post()
        chat.bump_soon(CHANNEL_ID)
        await settle(chat)
        return channel

    assert asyncio.run(scenario()).titles() == ["conversation", None, "extension"]


def test_showing_a_panel_replaces_the_one_of_the_same_kind():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        await chat.show(channel, panel(PanelKind.OFFER))
        await chat.show(channel, panel(PanelKind.OFFER))
        return channel

    assert asyncio.run(scenario()).titles() == ["offer"]


def test_a_panel_someone_else_deletes_is_posted_again():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        await chat.show(channel, panel(PanelKind.CONVERSATION))
        deleted = channel.messages[-1]
        await deleted.delete()  # by a moderator
        chat.message_deleted(CHANNEL_ID, deleted.id)
        await settle(chat)
        return channel

    assert asyncio.run(scenario()).titles() == ["conversation"]


def test_the_bots_own_deletions_are_not_mistaken_for_someone_elses():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        await chat.show(channel, panel(PanelKind.CONVERSATION))
        old = channel.messages[-1]
        channel.post()
        await chat.bump(CHANNEL_ID)
        chat.message_deleted(CHANNEL_ID, old.id)  # the bot deleted the old copy
        await settle(chat)
        return channel

    channel = asyncio.run(scenario())
    assert channel.titles() == [None, "conversation"]
    assert channel.sent == 2


def test_the_countdown_redraws_the_copy_at_the_bottom():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        shown = panel(PanelKind.CONVERSATION)
        await chat.show(channel, shown)
        channel.post()
        await chat.bump(CHANNEL_ID)
        still_live = await shown.redraw(discord.Embed(title="redrawn"))
        return channel, still_live

    channel, still_live = asyncio.run(scenario())
    assert still_live
    assert channel.titles() == [None, "redrawn"]


def test_a_countdown_started_by_show_follows_the_moves(monkeypatch):
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        steps = []

        async def sleep(seconds):
            steps.append(seconds)
            if len(steps) == 2:  # someone posts during the countdown
                channel.post()
                await chat.bump(CHANNEL_ID)

        monkeypatch.setattr(panels_module.asyncio, "sleep", sleep)
        monkeypatch.setattr("bot.adapters.driving.discord.ui.countdown.asyncio.sleep", sleep)
        monkeypatch.setattr("bot.adapters.driving.discord.ui.countdown.discord.utils.utcnow", lambda: NOW)
        shown = panel(PanelKind.SETUP, deadline=NOW + timedelta(seconds=15))
        await chat.show(channel, shown)
        await shown.countdown
        return channel

    channel = asyncio.run(scenario())
    assert channel.titles() == [None, "setup"]
    assert channel.messages[-1].edits >= 1  # the redraws after the move went to the new copy


def test_a_panel_removed_while_it_is_being_moved_leaves_no_copy():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        await chat.show(channel, panel(PanelKind.SETUP))
        channel.post()
        moving = asyncio.create_task(chat.bump(CHANNEL_ID))
        await asyncio.sleep(0)  # the move is posting its copy
        await chat.remove(CHANNEL_ID, PanelKind.SETUP)  # the host started the conversation
        await moving
        return channel

    assert asyncio.run(scenario()).titles() == [None]


def test_once_the_channel_is_deleted_nothing_moves_or_redraws():
    async def scenario():
        channel, chat = FakeChannel(), ChatPanels()
        shown = panel(PanelKind.CONVERSATION)
        await chat.show(channel, shown)
        chat.forget(CHANNEL_ID)
        channel.post()
        chat.bump_soon(CHANNEL_ID)
        await settle(chat)
        return channel, chat, await shown.redraw(discord.Embed())

    channel, chat, still_live = asyncio.run(scenario())
    assert not still_live
    assert not chat.tracks(CHANNEL_ID)
    assert channel.sent == 1


# --- After a restart -----------------------------------------------------------------


def test_the_bots_messages_from_before_a_restart_are_deleted():
    async def scenario():
        channel = FakeChannel()
        await channel.send(content=None, embed=discord.Embed(title="old"), view=None, allowed_mentions=None)
        channel.post()
        await delete_stale_messages(channel, BOT_ID)
        return channel

    assert asyncio.run(scenario()).titles() == [None]


DEADLINE = NOW + timedelta(minutes=10)


def open_channel(phase: Phase, *, started: bool = True) -> OpenChannel:
    return OpenChannel(
        channel_id=CHANNEL_ID,
        host_id=HOST_ID,
        phase=phase,
        deadline=DEADLINE,
        duration_minutes=30 if started else None,
        topic="Dune" if started else None,
    )


@pytest.mark.parametrize(
    ("phase", "kinds"),
    [
        (Phase.SETUP, [PanelKind.SETUP]),
        (Phase.RUNNING, [PanelKind.CONVERSATION]),
        (Phase.TIME_UP, [PanelKind.CONVERSATION, PanelKind.OFFER]),
        (Phase.EXTENDED, [PanelKind.EXTENSION]),
        (Phase.CLOSING, []),
    ],
)
def test_after_a_restart_each_channel_shows_the_panels_of_its_phase(phase, kinds):
    shown = panels_for(open_channel(phase, started=phase is not Phase.SETUP), "⏱️Book club")
    assert [panel.kind for panel in shown] == kinds


def test_after_a_restart_the_offer_and_the_conversation_end_at_the_right_times():
    conversation, offer = panels_for(open_channel(Phase.TIME_UP), "⏱️Book club")
    assert offer.deadline == DEADLINE
    assert conversation.deadline == DEADLINE - EXTENSION_OFFER_TIME
    assert conversation.draw(NOW).title == "⏱️Book club"
