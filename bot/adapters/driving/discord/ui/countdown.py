"""The countdowns the bot draws in its messages, and the redrawing that keeps them moving.

Each countdown is a bar of squares that shrinks as time runs out and turns
from green to yellow (from half the time left) to red (below a fifth), next to
the time left as a clock ("1:55"). Discord limits how often a bot can edit a
message, so a countdown is redrawn every few seconds, not every second; each
message also gives its deadline as a Discord timestamp, which every reader's
app keeps up to date by itself. The message moves to the bottom of the chat as
members post (panels.py), so the countdown redraws whichever copy is there.
"""

import asyncio
import math
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

import discord

BAR_LENGTH = 10  # squares

type Draw = Callable[[datetime], discord.Embed]
"""Draws a message's embed as it looks at a given moment."""


class Redrawable(Protocol):
    async def redraw(self, embed: discord.Embed) -> bool:
        """Show the embed in the message. Return False once there is no message to redraw any more."""


def time_left(deadline: datetime, total: timedelta, now: datetime) -> tuple[str, discord.Colour]:
    """The bar and clock for the time left at a given moment, and the colour that goes with them."""
    left = max(deadline - now, timedelta(0))
    share = left / total  # 1.0 when the time starts, 0.0 when it runs out
    filled = min(math.ceil(share * BAR_LENGTH), BAR_LENGTH)
    if share > 0.5:
        square, colour = "\N{LARGE GREEN SQUARE}", discord.Colour.green()
    elif share > 0.2:
        square, colour = "\N{LARGE YELLOW SQUARE}", discord.Colour.gold()
    else:
        square, colour = "\N{LARGE RED SQUARE}", discord.Colour.red()
    bar = square * filled + "\N{BLACK LARGE SQUARE}" * (BAR_LENGTH - filled)
    return f"{bar}  **{clock(left)}**", colour


def clock(left: timedelta) -> str:
    """The time left as minutes and seconds, such as "29:05". Part of a second counts as a whole one."""
    minutes, seconds = divmod(math.ceil(left.total_seconds()), 60)
    return f"{minutes}:{seconds:02}"


def next_redraw(seconds_left: float, step: int) -> int:
    """How many seconds will be left at the next redraw.

    Redraws fall on whole steps before the deadline (1:55, 1:50, ...), so the
    clock shows round numbers: this is the largest multiple of step that is
    below seconds_left. It is 0 or less once the last step has passed.
    """
    return (math.ceil(seconds_left / step) - 1) * step


async def count_down(
    target: Redrawable,
    deadline: datetime,
    *,
    step: int,
    draw: Draw,
    until_zero: bool = False,
) -> None:
    """Redraw the message's countdown every step seconds until the deadline.

    With until_zero, it is drawn once more at the deadline, showing no time
    left; otherwise the last redraw is one step before, because the message
    goes away then. Stops early once the target says it is gone.
    """
    last_drawn = math.inf
    while True:
        left = (deadline - discord.utils.utcnow()).total_seconds()
        # Never draw the same step twice, if the sleep below wakes up early.
        at = min(next_redraw(left, step), last_drawn - step)
        if at < (0 if until_zero else step):
            return
        await asyncio.sleep(max(0.0, left - at))
        # Drawn for the moment the step falls on, so the clock is round even
        # if the sleep ran a little long.
        if not await target.redraw(draw(deadline - timedelta(seconds=at))):
            return
        last_drawn = at
