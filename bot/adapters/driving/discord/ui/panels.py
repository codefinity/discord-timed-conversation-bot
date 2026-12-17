"""Keeps the bot's live messages at the bottom of each channel's chat, so they are always in view.

Each live message is a panel: the message asking the host to start, the
conversation panel, the offer of extra time and the extra time's countdown.
Discord can't pin a message to the bottom of a chat. So when someone posts in
a channel, the bot posts its panels again below, and deletes the old copies,
BUMP_DELAY seconds after the first new message, so that a burst of messages
moves them once. A panel's countdown carries on in its new copy. A panel that
someone else deletes is posted again in the same way.

Every message the bot posts in a channel's chat goes through ChatPanels.
"""

import asyncio
import logging
from collections.abc import Callable, Coroutine
from functools import partial
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

import discord

from bot.adapters.driving.discord.ui.countdown import Draw, count_down

log = logging.getLogger(__name__)

# How long after a message is posted the panels move below it, in seconds.
# Discord lets a bot post 5 messages every 5 seconds in a channel, and a
# channel has at most two panels.
BUMP_DELAY = 3.0

# How many of a channel's latest messages are searched for the bot's messages
# left over from before a restart.
STALE_SEARCH_LIMIT = 100


class PanelKind(StrEnum):
    SETUP = "setup"  # asks the host to start the conversation (setup.py)
    CONVERSATION = "conversation"  # the conversation panel (conversation.py)
    OFFER = "offer"  # the offer of extra time
    EXTENSION = "extension"  # the extra time's countdown


@dataclass(eq=False)
class Panel:
    """One of the bot's messages: kept at the bottom of its channel's chat while it is live, with a countdown."""

    kind: PanelKind
    draw: Draw
    view: Callable[[], discord.ui.View]
    """Makes the message's buttons. The copy registered in setup_hook handles the clicks."""
    deadline: datetime
    step: int
    """How often the countdown is redrawn, in seconds."""
    until_zero: bool = False
    """Whether the countdown is drawn once more at the deadline (see count_down)."""
    content: str | None = None
    mentions: discord.AllowedMentions = field(default_factory=discord.AllowedMentions.none)
    """Who is notified when the panel is first posted. Its copies notify nobody."""

    message: discord.Message | None = field(default=None, init=False)
    """The copy in the chat, or None once someone else has deleted it, until it is posted again."""
    live: bool = field(default=True, init=False)
    countdown: asyncio.Task[None] | None = field(default=None, init=False)

    async def redraw(self, embed: discord.Embed) -> bool:
        """Show the embed in the panel's current copy. Return False once the panel is no longer live."""
        message = self.message
        if self.live and message is not None:
            try:
                await message.edit(embed=embed)
            except discord.NotFound:
                pass  # Replaced by a new copy meanwhile, which was drawn as it was posted.
            except (discord.HTTPException, discord.RateLimited):
                log.warning("Could not redraw the countdown in message %s", message.id, exc_info=True)
        return self.live


class ChatPanels:
    """The live panels of every channel, kept at the bottom of its chat."""

    def __init__(self) -> None:
        self._panels: dict[int, list[Panel]] = {}  # channel ID -> its live panels, top to bottom
        self._channels: dict[int, discord.VoiceChannel] = {}
        # Showing, removing and moving a channel's panels take turns, so a
        # panel removed while it is being moved does not come back.
        self._locks: dict[int, asyncio.Lock] = {}
        self._bumps: dict[int, asyncio.Task[None]] = {}  # channel ID -> its scheduled move
        # asyncio keeps only weak references to tasks, so they are kept here until they finish.
        self._tasks: set[asyncio.Task[None]] = set()

    def tracks(self, channel_id: int) -> bool:
        """Whether the channel has live panels. After a restart, none has."""
        return bool(self._panels.get(channel_id))

    async def show(self, channel: discord.VoiceChannel, panel: Panel, *, notify: bool = True) -> None:
        """Post the panel at the bottom of the channel's chat, keep it there, and start its countdown.

        It replaces the channel's panel of the same kind, if it has one. With
        notify, the people panel.mentions names are notified. Raises
        discord.HTTPException if the panel can't be posted.
        """
        async with self._lock(channel.id):
            replaced = self._take(channel.id, panel.kind)
            panel.message = await _post(channel, panel, notify=notify)
            self._channels[channel.id] = channel
            self._panels.setdefault(channel.id, []).append(panel)
        if replaced is not None and replaced.message is not None:
            await _delete(replaced.message)
        panel.countdown = self._run(
            partial(
                count_down, panel, panel.deadline, step=panel.step, draw=panel.draw, until_zero=panel.until_zero
            )
        )

    async def remove(self, channel_id: int, kind: PanelKind) -> bool:
        """Delete the channel's panel of this kind. Return False if it has none."""
        async with self._lock(channel_id):
            panel = self._take(channel_id, kind)
        if panel is None:
            return False
        if panel.message is not None:
            await _delete(panel.message)
        return True

    async def retire(self, channel_id: int, kind: PanelKind) -> None:
        """Stop keeping the channel's panel of this kind at the bottom: it stays where it is, and scrolls away."""
        async with self._lock(channel_id):
            self._take(channel_id, kind)

    def forget(self, channel_id: int) -> None:
        """Stop everything for a channel that was deleted, which deleted its messages too."""
        for panel in self._panels.pop(channel_id, []):
            _stop(panel)
        self._channels.pop(channel_id, None)
        bump = self._bumps.pop(channel_id, None)
        if bump is not None:
            bump.cancel()

    def bump_soon(self, channel_id: int) -> None:
        """Move the channel's panels below a message just posted, BUMP_DELAY seconds from now.

        Messages posted before then are covered by the same move.
        """
        if not self.tracks(channel_id):
            return
        pending = self._bumps.get(channel_id)
        if pending is None or pending.done():
            self._bumps[channel_id] = self._run(partial(self._bump_later, channel_id))

    def message_deleted(self, channel_id: int, message_id: int) -> None:
        """Post a panel again if its copy was deleted, by someone other than the bot."""
        for panel in self._panels.get(channel_id, []):
            if panel.message is not None and panel.message.id == message_id:
                panel.message = None
                self.bump_soon(channel_id)

    async def bump(self, channel_id: int) -> None:
        """Post the channel's live panels again at the bottom of its chat, and delete the old copies."""
        async with self._lock(channel_id):
            channel = self._channels.get(channel_id)
            panels = self._panels.get(channel_id, [])
            old: list[discord.Message] = []
            for panel in panels if channel is not None else []:
                try:
                    copy = await _post(channel, panel, notify=False)
                except (discord.HTTPException, discord.RateLimited):
                    log.warning(
                        "Could not move a message to the bottom of channel %s", channel_id, exc_info=True
                    )
                    continue
                if panel.message is not None:
                    old.append(panel.message)
                panel.message = copy
        # The new copies are in place before the old ones go, so the chat is
        # never without them.
        for message in old:
            await _delete(message)

    async def _bump_later(self, channel_id: int) -> None:
        await asyncio.sleep(BUMP_DELAY)
        # From here, a new message schedules another move, as it may land
        # below the copies this one posts.
        if self._bumps.get(channel_id) is asyncio.current_task():
            del self._bumps[channel_id]
        await self.bump(channel_id)

    def _lock(self, channel_id: int) -> asyncio.Lock:
        return self._locks.setdefault(channel_id, asyncio.Lock())

    def _take(self, channel_id: int, kind: PanelKind) -> Panel | None:
        """Stop keeping the channel's panel of this kind, and return it."""
        panels = self._panels.get(channel_id, [])
        for panel in panels:
            if panel.kind is kind:
                panels.remove(panel)
                _stop(panel)
                return panel
        return None

    def _run(self, work: Callable[[], Coroutine[Any, Any, None]]) -> asyncio.Task[None]:
        """Run work in a task of its own. It is called inside the task, so a task stopped before it
        starts leaves no coroutine behind."""
        task = asyncio.create_task(_log_failure(work))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task


async def delete_stale_messages(channel: discord.VoiceChannel, author_id: int) -> None:
    """Delete the bot's messages among the channel's latest, left over from before a restart.

    Reading a channel's messages needs Read Message History. Without it, the
    old messages stay, and scroll away.
    """
    try:
        async for message in channel.history(limit=STALE_SEARCH_LIMIT):
            if message.author.id == author_id:
                await _delete(message)
    except discord.Forbidden:
        log.warning("Could not look for old messages to delete: the bot is missing Read Message History")


async def _post(channel: discord.VoiceChannel, panel: Panel, *, notify: bool) -> discord.Message:
    view = panel.view()
    message = await channel.send(
        content=panel.content,
        embed=panel.draw(discord.utils.utcnow()),
        view=view,
        allowed_mentions=panel.mentions if notify else discord.AllowedMentions.none(),
    )
    # The view registered in setup_hook handles clicks on every copy, including
    # copies posted before a restart. Stop this one so discord.py does not keep
    # a view in memory for every copy ever posted.
    view.stop()
    return message


async def _delete(message: discord.Message) -> None:
    try:
        await message.delete()
    except discord.NotFound:
        pass  # Already deleted.
    except (discord.HTTPException, discord.RateLimited):
        log.warning("Could not delete message %s", message.id, exc_info=True)


def _stop(panel: Panel) -> None:
    panel.live = False
    if panel.countdown is not None:
        panel.countdown.cancel()


async def _log_failure(work: Callable[[], Coroutine[Any, Any, None]]) -> None:
    try:
        await work()
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("A countdown or a move to the bottom of the chat failed")
