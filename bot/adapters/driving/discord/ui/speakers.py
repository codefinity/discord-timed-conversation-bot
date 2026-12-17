"""Discord UI for features 7 to 9: the host mutes, unmutes and bans speakers.

The conversation panel and the extra time's countdown have Mute, Unmute and
Ban buttons (see ConversationView). Each shows the host, and only them, a
menu of the members it can act on; picking one acts at once. The menu is not
kept across restarts: it stops working after MENU_TIMEOUT, and the host
clicks the button again.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

import discord

from bot.adapters.driving.discord.ui.messages import (
    client_of,
    explain,
    refuse,
    reply,
    report_failure,
)
from bot.adapters.driving.discord.use_cases import UseCases
from bot.core.domain.errors import DomainError
from bot.core.ports.driving.commands.speakers import (
    BanSpeakerUseCase,
    MuteSpeakerUseCase,
    SpeakerRequest,
    UnmuteSpeakerUseCase,
)
from bot.core.ports.driving.queries.speakers import GetSpeakersRequest, Speakers

log = logging.getLogger(__name__)

# How long a menu works once the host has opened it, in seconds.
MENU_TIMEOUT = 120

# Discord shows at most 25 options in a menu.
MAX_OPTIONS = 25

type SpeakerCommand = MuteSpeakerUseCase | UnmuteSpeakerUseCase | BanSpeakerUseCase


@dataclass(frozen=True)
class SpeakerAction:
    """What one of the Mute, Unmute and Ban buttons does."""

    verb: str
    emoji: str
    question: str
    """Asked above the menu."""
    nobody: str
    """Said instead of showing an empty menu."""
    done: str
    """Said once it is done, with {name} for the speaker's name."""
    members: Callable[[Speakers], tuple[int, ...]]
    command: Callable[[UseCases], SpeakerCommand]


MUTE = SpeakerAction(
    verb="mute",
    emoji="\N{SPEAKER WITH CANCELLATION STROKE}",
    question="Who do you want to mute? They stay muted in this channel, even if they leave "
    "and come back, until you unmute them.",
    nobody="There's nobody else in the channel to mute.",
    done="Muted {name}.",
    members=lambda speakers: speakers.can_mute,
    command=lambda use_cases: use_cases.mute_speaker,
)

UNMUTE = SpeakerAction(
    verb="unmute",
    emoji="\N{SPEAKER WITH THREE SOUND WAVES}",
    question="Who do you want to unmute?",
    nobody="You haven't muted anyone.",
    done="Unmuted {name}.",
    members=lambda speakers: speakers.can_unmute,
    command=lambda use_cases: use_cases.unmute_speaker,
)

BAN = SpeakerAction(
    verb="ban",
    emoji="\N{NO ENTRY SIGN}",
    question="Who do you want to ban? They're disconnected at once, and can't join this "
    "channel again while it lasts.",
    nobody="There's nobody else in the channel to ban.",
    done="Banned {name} from this channel.",
    members=lambda speakers: speakers.can_ban,
    command=lambda use_cases: use_cases.ban_speaker,
)


async def choose_speaker(interaction: discord.Interaction, action: SpeakerAction) -> None:
    """Show the host a menu of the members the clicked button can act on."""
    channel_id = cast(int, interaction.channel_id)
    client = client_of(interaction)
    request = GetSpeakersRequest(channel_id=channel_id, actor_id=interaction.user.id)
    try:
        speakers = await client.use_cases.get_speakers.execute(request)
    except DomainError as error:
        await refuse(interaction, error)
        return

    member_ids = action.members(speakers)[:MAX_OPTIONS]
    if not member_ids:
        await reply(interaction, action.nobody)
        return

    # Looking up members who have left voice takes a request to Discord each.
    await interaction.response.defer(ephemeral=True, thinking=True)
    guild = cast(discord.Guild, interaction.guild)
    in_channel = set(speakers.can_ban)
    options = [
        discord.SelectOption(
            label=await member_name(guild, member_id),
            value=str(member_id),
            description=None if member_id in in_channel else "Not in the channel now",
        )
        for member_id in member_ids
    ]
    menu = SpeakerMenu(action, channel_id, options)
    menu.message = await interaction.followup.send(action.question, view=menu, ephemeral=True, wait=True)


async def member_name(guild: discord.Guild, member_id: int) -> str:
    """The member's name in the server.

    discord.py caches only the members connected to voice, so the others are
    asked from Discord.
    """
    member = guild.get_member(member_id)
    if member is None:
        try:
            member = await guild.fetch_member(member_id)
        except discord.HTTPException:
            return "Someone who has left the server"
    return member.display_name


class SpeakerMenu(discord.ui.View):
    """The menu of the members one button can act on. Only the host sees it."""

    def __init__(self, action: SpeakerAction, channel_id: int, options: list[discord.SelectOption]) -> None:
        super().__init__(timeout=MENU_TIMEOUT)
        self.action = action
        self.channel_id = channel_id
        self.names = {int(option.value): option.label for option in options}
        self.message: discord.WebhookMessage | None = None
        self.pick: discord.ui.Select[SpeakerMenu] = discord.ui.Select(
            placeholder=f"Choose whom to {action.verb}", options=options
        )
        self.pick.callback = self.picked
        self.add_item(self.pick)

    async def picked(self, interaction: discord.Interaction) -> None:
        member_id = int(self.pick.values[0])
        await interaction.response.defer()  # The menu itself is edited with the outcome.
        request = SpeakerRequest(
            channel_id=self.channel_id, actor_id=interaction.user.id, member_id=member_id
        )
        try:
            await self.action.command(client_of(interaction).use_cases).execute(request)
        except DomainError as error:
            outcome = explain(error)
        else:
            name = discord.utils.escape_markdown(self.names[member_id])
            outcome = f"{self.action.emoji} {self.action.done.format(name=f'**{name}**')}"
        self.stop()
        await interaction.edit_original_response(content=outcome, view=None)

    async def on_timeout(self) -> None:
        if self.message is None:
            return
        try:
            await self.message.edit(
                content="This menu has expired. Click the button again to choose.", view=None
            )
        except discord.HTTPException:
            log.debug("Could not remove an expired menu", exc_info=True)

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await report_failure(interaction, error)
