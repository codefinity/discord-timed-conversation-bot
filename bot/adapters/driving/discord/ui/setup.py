"""Discord UI for features 2 and 3: the message that asks a new channel's host to start
the conversation, with its countdown, and the Start Timed Conversation popup.

The bot creates the channel as soon as a member joins a trigger channel, called
"<member>'s Channel". Discord only lets a bot open a popup in reply to a click,
so the bot then posts a message in the new channel with a button that opens
it, and a countdown to when the channel is deleted unless the host starts the
conversation. Once they have, the message is replaced by the conversation panel.
Both are panels, kept at the bottom of the chat (panels.py).
"""

import logging
from datetime import datetime
from functools import partial
from typing import Any, cast

import discord

from bot.adapters.driving.discord.ui.conversation import (
    conversation_panel,
    delete_quietly,
    end_channel,
)
from bot.adapters.driving.discord.ui.countdown import time_left
from bot.adapters.driving.discord.ui.messages import (
    client_of,
    duration_choices,
    minutes,
    refuse,
    reply,
    report_failure,
)
from bot.adapters.driving.discord.ui.panels import Panel, PanelKind
from bot.core.domain.errors import DomainError
from bot.core.domain.temp_channel import (
    CONVERSATION_ICON,
    EXTENSION_TIME,
    NAME_MAX_LENGTH,
    SETUP_TIME_LIMIT,
    TOPIC_MAX_LENGTH,
    USER_LIMIT,
)
from bot.core.ports.driving.commands.conversation import StartConversationRequest
from bot.core.ports.driving.queries.conversation import (
    ConversationSetup,
    GetConversationSetupRequest,
)

log = logging.getLogger(__name__)

# How often the setup countdown is redrawn, in seconds. Discord limits how
# often a bot can edit messages, so it cannot be redrawn every second.
SETUP_STEP = 5


def setup_prompt(host_id: int, deadline: datetime) -> Panel:
    """Asks the host, in the new channel's text chat, to start the conversation before the deadline."""
    return Panel(
        kind=PanelKind.SETUP,
        draw=partial(setup_prompt_embed, deadline),
        view=SetupPromptView,
        deadline=deadline,
        step=SETUP_STEP,
        content=f"<@{host_id}>",
        mentions=discord.AllowedMentions(users=[discord.Object(id=host_id)]),
    )


def setup_prompt_embed(deadline: datetime, now: datetime) -> discord.Embed:
    """The prompt as it looks at a given moment: a bar and a clock showing the time left."""
    line, colour = time_left(deadline, SETUP_TIME_LIMIT, now)
    embed = discord.Embed(
        title="\N{STOPWATCH} Start your timed conversation",
        description="Click **Start Timed Conversation** to name this channel, set its topic "
        f"and choose how long to talk: {duration_choices()}. If you don't, the channel "
        f"will be deleted at {discord.utils.format_dt(deadline, 'T')}.",
        colour=colour,
    )
    embed.add_field(name="Time left", value=line, inline=False)
    embed.set_footer(text=f"Up to {USER_LIMIT} people can join this channel.")
    return embed


class SetupPromptView(discord.ui.View):
    """The buttons under the prompt. Their fixed custom IDs act on the channel the prompt is in."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Start Timed Conversation",
        emoji="\N{STOPWATCH}",
        style=discord.ButtonStyle.primary,
        custom_id="timedconv:start",
    )
    async def start(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        # Refuse anyone but the host, and a host who is too late, before the popup opens.
        setup = await _conversation_setup(interaction)
        if setup is not None:
            await interaction.response.send_modal(StartConversationModal(setup.duration_choices))

    @discord.ui.button(
        label="End Channel",
        emoji="\N{OCTAGONAL SIGN}",
        style=discord.ButtonStyle.danger,
        custom_id="timedconv:cancel",
    )
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await end_channel(interaction)

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await report_failure(interaction, error)


async def _conversation_setup(interaction: discord.Interaction) -> ConversationSetup | None:
    """Return what the popup offers, or refuse a member who cannot start the conversation."""
    request = GetConversationSetupRequest(
        channel_id=cast(int, interaction.channel_id), actor_id=interaction.user.id
    )
    try:
        return await client_of(interaction).use_cases.get_conversation_setup.execute(request)
    except DomainError as error:
        await refuse(interaction, error)
        return None


class StartConversationModal(discord.ui.Modal, title="Start Timed Conversation"):
    """The popup that asks for the channel's name, topic and how long to talk. All three are required."""

    def __init__(self, choices: tuple[int, ...]) -> None:
        super().__init__()
        self.channel_name: discord.ui.TextInput = discord.ui.TextInput(
            min_length=1,
            max_length=NAME_MAX_LENGTH,
            placeholder="For example: Book club",
        )
        self.topic: discord.ui.TextInput = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            min_length=1,
            max_length=TOPIC_MAX_LENGTH,
            placeholder="What will you talk about?",
        )
        self.duration: discord.ui.Select = discord.ui.Select(
            placeholder="Choose how long to talk",
            options=[
                discord.SelectOption(label=f"{choice} minutes", value=str(choice)) for choice in choices
            ],
            min_values=1,
            max_values=1,
            required=True,
        )
        self.add_item(
            discord.ui.Label(
                text="Channel Name",
                description=f"The bot adds {CONVERSATION_ICON} in front of it.",
                component=self.channel_name,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Topic",
                description="Shown under the channel's name, after the minutes passed, "
                f'such as "12/{choices[0]} min".',
                component=self.topic,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Time Duration For Discussion",
                description=f"When the time is up, you can add {minutes(EXTENSION_TIME)}, once.",
                component=self.duration,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # Renaming and setting the topic are two requests to Discord, which can
        # take longer than the 3 seconds Discord allows for a reply.
        await interaction.response.defer(ephemeral=True, thinking=True)
        client = client_of(interaction)
        request = StartConversationRequest(
            channel_id=cast(int, interaction.channel_id),
            actor_id=interaction.user.id,
            name=self.channel_name.value,
            topic=self.topic.value,
            duration_minutes=chosen_minutes(self.duration.values),
        )
        try:
            started = await client.use_cases.start_conversation.execute(request)
        except DomainError as error:
            await refuse(interaction, error)
            return
        # Show the minutes that have passed in front of the topic, under the channel's name.
        client.watch_status(request.channel_id)

        # The prompt has done its job: the conversation panel takes its place.
        if not await client.panels.remove(request.channel_id, PanelKind.SETUP):
            await delete_quietly(interaction.message)  # A prompt posted before a restart.

        ends_at = discord.utils.format_dt(started.deadline, "t")
        if started.discord_updated:
            message = (
                f"**{discord.utils.escape_markdown(started.name)}** has started. "
                f"It ends at {ends_at}."
            )
        else:
            message = (
                f"Your conversation has started, and ends at {ends_at}, but Discord didn't let me "
                "rename the channel just now."
            )
        channel = interaction.client.get_channel(request.channel_id)
        try:
            if not isinstance(channel, discord.VoiceChannel):
                raise LookupError(f"Voice channel {request.channel_id} not found")
            await client.panels.show(channel, conversation_panel(interaction.user.id, started))
        except (discord.HTTPException, LookupError):
            log.exception("Could not post the conversation panel in channel %s", request.channel_id)
            message += " I couldn't post its countdown, though."
        await reply(interaction, message)

    async def on_error(self, interaction: discord.Interaction, error: Exception, /) -> None:
        await report_failure(interaction, error)


def chosen_minutes(values: list[str]) -> int:
    """The conversation length chosen in the popup, or 0, which the core refuses, if there is none."""
    return int(values[0]) if values and values[0].isdecimal() else 0
