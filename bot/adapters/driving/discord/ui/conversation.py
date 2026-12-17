"""Discord UI for features 3, 5 and 6: the conversation's timer, the offer of extra time, and the End button.

Once the host has started the conversation, the bot posts a panel with its
name, topic and a countdown, and the buttons to mute, unmute and ban speakers
(features 7 to 9, in speakers.py). When the time is up, it posts an offer of extra
time that mentions the host; if they take it, the offer is replaced by a
countdown of the extra time. Each of these is a panel, kept at the bottom of
the chat (panels.py). Buttons have fixed custom IDs, and act on the channel
they are in.
"""

import logging
from datetime import datetime
from functools import partial
from typing import Any, cast

import discord

from bot.adapters.driving.discord.ui.countdown import time_left
from bot.adapters.driving.discord.ui.messages import (
    client_of,
    minutes,
    refuse,
    reply,
    report_failure,
)
from bot.adapters.driving.discord.ui.panels import Panel, PanelKind
from bot.adapters.driving.discord.ui.speakers import BAN, MUTE, UNMUTE, choose_speaker
from bot.core.domain.errors import DomainError
from bot.core.domain.temp_channel import EXTENSION_OFFER_TIME, EXTENSION_TIME, USER_LIMIT
from bot.core.ports.driving.commands.conversation import HostActionRequest, StartedConversation

log = logging.getLogger(__name__)

# How often each countdown is redrawn, in seconds. Discord limits how often a
# bot can edit messages, and a long countdown has its time in each reader's
# own clock as well (format_dt), so it need not move every few seconds.
CONVERSATION_STEP = 60
OFFER_STEP = 5
EXTENSION_STEP = 15

EXTEND_LABEL = f"Extend by {minutes(EXTENSION_TIME)}"


# --- Feature 3: the conversation's timer -----------------------------------------


def conversation_panel(host_id: int, started: StartedConversation) -> Panel:
    """The conversation's name, topic and countdown, with the host's buttons."""
    return Panel(
        kind=PanelKind.CONVERSATION,
        draw=partial(conversation_embed, started, host_id),
        view=ConversationView,
        deadline=started.deadline,
        step=CONVERSATION_STEP,
        until_zero=True,  # It stays during the offer, showing the time is up.
    )


def conversation_embed(started: StartedConversation, host_id: int, now: datetime) -> discord.Embed:
    """The conversation panel as it looks at a given moment."""
    line, colour = time_left(started.deadline, started.duration, now)
    embed = discord.Embed(
        title=started.name,  # It starts with the conversation's icon.
        description=f"**Topic:** {started.topic}",
        colour=colour,
    )
    over = now >= started.deadline
    embed.add_field(name="Time's up" if over else "Time left", value=line, inline=False)
    embed.add_field(name="Host", value=f"<@{host_id}>")
    embed.add_field(name="Length", value=minutes(started.duration))
    embed.add_field(name="Ends at", value=discord.utils.format_dt(started.deadline, "t"))
    embed.set_footer(
        text=f"Up to {USER_LIMIT} people can join. "
        f"When the time is up, the host can add {minutes(EXTENSION_TIME)}, once."
    )
    return embed


class ConversationView(discord.ui.View):
    """The buttons under the conversation panel and the extra time's countdown.

    The host's speaker buttons on the first row, End on the second.
    """

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Mute", emoji=MUTE.emoji, style=discord.ButtonStyle.secondary, custom_id="timedconv:mute", row=0
    )
    async def mute(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await choose_speaker(interaction, MUTE)

    @discord.ui.button(
        label="Unmute",
        emoji=UNMUTE.emoji,
        style=discord.ButtonStyle.secondary,
        custom_id="timedconv:unmute",
        row=0,
    )
    async def unmute(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await choose_speaker(interaction, UNMUTE)

    @discord.ui.button(
        label="Ban", emoji=BAN.emoji, style=discord.ButtonStyle.secondary, custom_id="timedconv:ban", row=0
    )
    async def ban(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await choose_speaker(interaction, BAN)

    @discord.ui.button(
        label="End Conversation",
        emoji="\N{OCTAGONAL SIGN}",
        style=discord.ButtonStyle.danger,
        custom_id="timedconv:end",
        row=1,
    )
    async def end(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await end_channel(interaction)

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await report_failure(interaction, error)


# --- Features 5 and 6: extra time ---------------------------------------------


def extension_offer(host_id: int, deadline: datetime) -> Panel:
    """Tells the host the time is up, and offers them extra time until the deadline."""
    return Panel(
        kind=PanelKind.OFFER,
        draw=partial(extension_offer_embed, deadline),
        view=ExtensionOfferView,
        deadline=deadline,
        step=OFFER_STEP,
        content=f"<@{host_id}>",
        mentions=discord.AllowedMentions(users=[discord.Object(id=host_id)]),
    )


def extension_offer_embed(deadline: datetime, now: datetime) -> discord.Embed:
    """The offer of extra time as it looks at a given moment."""
    line, colour = time_left(deadline, EXTENSION_OFFER_TIME, now)
    embed = discord.Embed(
        title="\N{ALARM CLOCK} Time's up!",
        description=f"Click **{EXTEND_LABEL}** to keep talking. If you don't, this channel "
        f"will be deleted at {discord.utils.format_dt(deadline, 'T')}. "
        "The conversation can be extended only once.",
        colour=colour,
    )
    embed.add_field(name="Time left to extend", value=line, inline=False)
    return embed


def extension_panel(deadline: datetime) -> Panel:
    """The countdown of the extra time, with the host's buttons."""
    return Panel(
        kind=PanelKind.EXTENSION,
        draw=partial(extension_embed, deadline),
        view=ConversationView,
        deadline=deadline,
        step=EXTENSION_STEP,
    )


def extension_embed(deadline: datetime, now: datetime) -> discord.Embed:
    """The extra time's countdown as it looks at a given moment."""
    line, colour = time_left(deadline, EXTENSION_TIME, now)
    embed = discord.Embed(
        title=f"\N{HOURGLASS WITH FLOWING SAND} {minutes(EXTENSION_TIME)} more",
        description="The conversation has been extended. When this time is up, at "
        f"{discord.utils.format_dt(deadline, 'T')}, the channel will be deleted. "
        "It can't be extended again.",
        colour=colour,
    )
    embed.add_field(name="Time left", value=line, inline=False)
    return embed


class ExtensionOfferView(discord.ui.View):
    """The button under the offer of extra time."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label=EXTEND_LABEL,
        emoji="\N{HEAVY PLUS SIGN}",
        style=discord.ButtonStyle.success,
        custom_id="timedconv:extend",
    )
    async def extend(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await extend_conversation(interaction)

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await report_failure(interaction, error)


# --- Button handlers -------------------------------------------------------------


def host_request(interaction: discord.Interaction) -> HostActionRequest:
    return HostActionRequest(channel_id=cast(int, interaction.channel_id), actor_id=interaction.user.id)


async def end_channel(interaction: discord.Interaction) -> None:
    """Delete the channel if the member is its host, for every End button."""
    # Acknowledge the click without a visible reply: deleting the channel
    # deletes its text chat, the clicked message included, so the bot only
    # replies if it refuses.
    await interaction.response.defer()
    try:
        await client_of(interaction).use_cases.end_channel.execute(host_request(interaction))
    except DomainError as error:
        await refuse(interaction, error)


async def extend_conversation(interaction: discord.Interaction) -> None:
    """Give the conversation extra time if the member is its host, and show its countdown."""
    # The countdown of the extra time is the answer everyone sees, so the
    # click is acknowledged without a reply of its own.
    await interaction.response.defer()
    client = client_of(interaction)
    try:
        deadline = await client.use_cases.extend_conversation.execute(host_request(interaction))
    except DomainError as error:
        await refuse(interaction, error)
        return
    channel_id = cast(int, interaction.channel_id)
    # The status said the time was up: count the extra time in instead.
    client.watch_status(channel_id)

    # The offer has done its job: the extra time's countdown takes its place,
    # with the same buttons as the conversation panel, which can scroll away.
    if not await client.panels.remove(channel_id, PanelKind.OFFER):
        await delete_quietly(interaction.message)  # An offer posted before a restart.
    await client.panels.retire(channel_id, PanelKind.CONVERSATION)

    channel = interaction.client.get_channel(channel_id)
    try:
        if not isinstance(channel, discord.VoiceChannel):
            raise LookupError(f"Voice channel {channel_id} not found")
        await client.panels.show(channel, extension_panel(deadline))
    except (discord.HTTPException, LookupError):
        log.exception("Could not post the extra time's countdown in channel %s", interaction.channel_id)
        await reply(
            interaction,
            f"The conversation now ends at {discord.utils.format_dt(deadline, 'T')}, "
            "but I couldn't post its countdown.",
        )


async def delete_quietly(message: discord.Message | None) -> None:
    """Delete a message the bot no longer needs, if it is still there."""
    if message is None:
        return
    try:
        await message.delete()
    except discord.NotFound:
        pass  # Already deleted.
    except discord.HTTPException:
        log.warning("Could not delete message %s", message.id, exc_info=True)
