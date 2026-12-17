"""The visual countdowns: the setup prompt's 2 minutes, the conversation, the offer and the extra time."""

import asyncio
from datetime import UTC, datetime, timedelta

import discord
import pytest

from bot.adapters.driving.discord.ui import countdown
from bot.adapters.driving.discord.ui.conversation import (
    conversation_embed,
    extension_embed,
    extension_offer_embed,
)
from bot.adapters.driving.discord.ui.countdown import next_redraw
from bot.adapters.driving.discord.ui.setup import chosen_minutes, setup_prompt_embed
from bot.core.ports.driving.commands.conversation import StartedConversation

DEADLINE = datetime(2026, 12, 17, 18, 0, tzinfo=UTC)
GREEN, YELLOW, RED, EMPTY = "🟩", "🟨", "🟥", "⬛"


def time_left_field(embed: discord.Embed) -> str:
    return embed.fields[0].value


def setup_prompt(seconds_left: float) -> discord.Embed:
    return setup_prompt_embed(DEADLINE, DEADLINE - timedelta(seconds=seconds_left))


@pytest.mark.parametrize(
    ("seconds_left", "bar", "clock", "colour"),
    [
        (120, GREEN * 10, "2:00", discord.Colour.green()),
        (115, GREEN * 10, "1:55", discord.Colour.green()),
        (65, GREEN * 6 + EMPTY * 4, "1:05", discord.Colour.green()),
        (60, YELLOW * 5 + EMPTY * 5, "1:00", discord.Colour.gold()),
        (25, YELLOW * 3 + EMPTY * 7, "0:25", discord.Colour.gold()),
        (20, RED * 2 + EMPTY * 8, "0:20", discord.Colour.red()),
        (5, RED + EMPTY * 9, "0:05", discord.Colour.red()),
        (0, EMPTY * 10, "0:00", discord.Colour.red()),
    ],
)
def test_the_setup_bar_shrinks_and_changes_colour_over_2_minutes(seconds_left, bar, clock, colour):
    embed = setup_prompt(seconds_left)
    assert (time_left_field(embed), embed.colour) == (f"{bar}  **{clock}**", colour)


def test_a_part_second_left_shows_as_a_whole_second():
    assert time_left_field(setup_prompt(4.2)).endswith("**0:05**")


def test_a_late_redraw_shows_no_time_left():
    assert time_left_field(setup_prompt(-3)) == f"{EMPTY * 10}  **0:00**"


def test_the_setup_prompt_says_when_the_channel_will_be_deleted_and_the_choices():
    description = setup_prompt(120).description
    assert f"<t:{int(DEADLINE.timestamp())}:T>" in description
    assert "20, 30, 40 or 50 minutes" in description


STARTED = StartedConversation(
    name="⏱️Book club", topic="Dune", duration=timedelta(minutes=30), deadline=DEADLINE
)


def test_the_conversation_panel_shows_its_name_topic_and_time_left():
    embed = conversation_embed(STARTED, 100, DEADLINE - timedelta(minutes=29))
    assert embed.title == "⏱️Book club"
    assert "Dune" in embed.description
    assert embed.fields[0].name == "Time left"
    assert time_left_field(embed) == f"{GREEN * 10}  **29:00**"
    assert embed.fields[1].value == "<@100>"
    assert embed.fields[2].value == "30 minutes"


def test_the_conversation_panel_says_when_the_time_is_up():
    embed = conversation_embed(STARTED, 100, DEADLINE)
    assert embed.fields[0].name == "Time's up"
    assert time_left_field(embed) == f"{EMPTY * 10}  **0:00**"


def test_the_offer_counts_down_its_minute():
    embed = extension_offer_embed(DEADLINE, DEADLINE - timedelta(seconds=30))
    assert time_left_field(embed) == f"{YELLOW * 5}{EMPTY * 5}  **0:30**"
    assert "Extend by 5 minutes" in embed.description


def test_the_extra_time_counts_down_its_5_minutes():
    embed = extension_embed(DEADLINE, DEADLINE - timedelta(minutes=5))
    assert time_left_field(embed) == f"{GREEN * 10}  **5:00**"


@pytest.mark.parametrize(
    ("seconds_left", "step", "redraw_at"),
    [
        (120, 5, 115),  # the first redraw is one step after the start
        (119.99, 5, 115),
        (117, 5, 115),
        (115, 5, 110),
        (4, 5, 0),  # the last step: 0 means the deadline itself
        (0, 5, -5),  # nothing left to draw
        (1800, 60, 1740),
        (1799.5, 60, 1740),
    ],
)
def test_redraws_fall_on_whole_steps_before_the_deadline(seconds_left, step, redraw_at):
    assert next_redraw(seconds_left, step) == redraw_at


@pytest.mark.parametrize(("values", "minutes"), [(["30"], 30), ([], 0), (["abc"], 0), (["-5"], 0)])
def test_the_chosen_length_is_read_from_the_popup(values, minutes):
    assert chosen_minutes(values) == minutes


# --- The redraw loop, on a simulated clock -------------------------------------------


class FakePanel:
    """A message to redraw, which goes away after a number of redraws."""

    def __init__(self, gone_after: int | None = None) -> None:
        self.redraws = 0
        self.gone_after = gone_after

    async def redraw(self, embed):
        if self.gone_after is not None and self.redraws >= self.gone_after:
            return False
        self.redraws += 1
        return True


def redraws(monkeypatch, *, seconds_left, step, until_zero=False, oversleep=0.0, panel=None):
    """Run count_down on a simulated clock; return the seconds left that each redraw showed."""
    now = DEADLINE - timedelta(seconds=seconds_left)
    drawn: list[float] = []

    def utcnow():
        return now

    async def sleep(seconds):
        nonlocal now
        now += timedelta(seconds=seconds + oversleep)

    def draw(at):
        drawn.append((DEADLINE - at).total_seconds())
        return discord.Embed()

    monkeypatch.setattr(countdown.discord.utils, "utcnow", utcnow)
    monkeypatch.setattr(countdown.asyncio, "sleep", sleep)
    asyncio.run(
        countdown.count_down(
            panel or FakePanel(), DEADLINE, step=step, draw=draw, until_zero=until_zero
        )
    )
    return drawn


def test_the_setup_countdown_is_redrawn_every_5_seconds_until_its_last_step(monkeypatch):
    assert redraws(monkeypatch, seconds_left=120, step=5) == list(range(115, 0, -5))


def test_the_conversation_countdown_is_redrawn_every_minute_and_at_the_end(monkeypatch):
    assert redraws(monkeypatch, seconds_left=1800, step=60, until_zero=True) == list(
        range(1740, -1, -60)
    )


def test_late_wake_ups_still_draw_each_step_once_on_a_round_number(monkeypatch):
    assert redraws(monkeypatch, seconds_left=30, step=5, until_zero=True, oversleep=0.4) == [
        25,
        20,
        15,
        10,
        5,
        0,
    ]


def test_redrawing_stops_once_the_message_is_gone_for_good(monkeypatch):
    panel = FakePanel(gone_after=2)
    drawn = redraws(monkeypatch, seconds_left=120, step=5, panel=panel)
    assert panel.redraws == 2 and len(drawn) == 3  # the third redraw found it gone
