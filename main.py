"""Starts the bot.

This is the composition root: the only place that reads the configuration and
decides which adapters the core uses.
"""

import asyncio
import os
from dataclasses import dataclass
from pathlib import Path

import discord
from dotenv import load_dotenv

from bot.adapters.driven.discord.voice_platform import DiscordVoicePlatform
from bot.adapters.driven.sqlite.channel_repository import SqliteChannelRepository
from bot.adapters.driven.system.clock import SystemClock
from bot.adapters.driving.discord.client import TimedConversationClient
from bot.adapters.driving.discord.use_cases import UseCases
from bot.core.ports.driven.channel_repository import ChannelRepository
from bot.core.ports.driven.clock import Clock
from bot.core.use_cases.commands.ban_speaker import BanSpeaker
from bot.core.use_cases.commands.close_empty_channel import CloseEmptyChannel
from bot.core.use_cases.commands.create_channel import CreateChannel
from bot.core.use_cases.commands.end_channel import EndChannel
from bot.core.use_cases.commands.end_deleted_channel import EndDeletedChannel
from bot.core.use_cases.commands.extend_conversation import ExtendConversation
from bot.core.use_cases.commands.handle_deadline import HandleDeadline
from bot.core.use_cases.commands.mute_speaker import MuteSpeaker
from bot.core.use_cases.commands.reconcile import Reconcile
from bot.core.use_cases.commands.refresh_status import RefreshStatus
from bot.core.use_cases.commands.start_conversation import StartConversation
from bot.core.use_cases.commands.sync_server_mute import SyncServerMute
from bot.core.use_cases.commands.unmute_speaker import UnmuteSpeaker
from bot.core.use_cases.queries.get_conversation_setup import GetConversationSetup
from bot.core.use_cases.queries.get_speakers import GetSpeakers
from bot.core.use_cases.queries.list_open_channels import ListOpenChannels


@dataclass(frozen=True)
class Settings:
    token: str
    trigger_channel_ids: frozenset[int]
    database_path: Path


def parse_channel_ids(raw: str) -> frozenset[int]:
    """Parse channel IDs separated by commas, or raise ValueError.

    Spaces and empty entries (such as a trailing comma) are ignored.
    """
    entries = [entry.strip() for entry in raw.split(",") if entry.strip()]
    if not entries or not all(entry.isdecimal() for entry in entries):
        raise ValueError(f"not a list of channel IDs: {raw!r}")
    return frozenset(int(entry) for entry in entries)


def load_settings() -> Settings:
    """Read the settings from the environment, after loading them from .env."""
    load_dotenv()

    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        raise SystemExit("DISCORD_TOKEN is not set. Add the bot's token to the .env file.")

    try:
        trigger_channel_ids = parse_channel_ids(os.getenv("TRIGGER_CHANNEL_IDS", ""))
    except ValueError:
        raise SystemExit(
            "TRIGGER_CHANNEL_IDS must list the numeric IDs of the trigger voice channels, "
            "separated by commas."
        ) from None

    return Settings(
        token=token,
        trigger_channel_ids=trigger_channel_ids,
        database_path=Path(os.getenv("DATABASE_PATH", "bot.db")),
    )


def build_use_cases(
    client: TimedConversationClient,
    repository: ChannelRepository,
    clock: Clock,
    trigger_channel_ids: frozenset[int],
) -> UseCases:
    platform = DiscordVoicePlatform(client)
    close_empty_channel = CloseEmptyChannel(platform=platform, repository=repository)
    sync_server_mute = SyncServerMute(platform=platform, repository=repository)
    return UseCases(
        create_channel=CreateChannel(
            platform=platform,
            repository=repository,
            clock=clock,
            trigger_channel_ids=trigger_channel_ids,
        ),
        start_conversation=StartConversation(platform=platform, repository=repository, clock=clock),
        extend_conversation=ExtendConversation(repository=repository, clock=clock),
        end_channel=EndChannel(platform=platform, repository=repository),
        mute_speaker=MuteSpeaker(platform=platform, repository=repository),
        unmute_speaker=UnmuteSpeaker(platform=platform, repository=repository),
        ban_speaker=BanSpeaker(platform=platform, repository=repository),
        handle_deadline=HandleDeadline(platform=platform, repository=repository, clock=clock),
        refresh_status=RefreshStatus(platform=platform, repository=repository, clock=clock),
        sync_server_mute=sync_server_mute,
        close_empty_channel=close_empty_channel,
        end_deleted_channel=EndDeletedChannel(repository=repository),
        reconcile=Reconcile(
            repository=repository,
            close_empty_channel=close_empty_channel,
            sync_server_mute=sync_server_mute,
        ),
        get_conversation_setup=GetConversationSetup(repository=repository, clock=clock),
        list_open_channels=ListOpenChannels(repository=repository),
        get_speakers=GetSpeakers(platform=platform, repository=repository),
    )


async def run(settings: Settings) -> None:
    repository = await SqliteChannelRepository.open(settings.database_path)
    try:
        client = TimedConversationClient(trigger_channel_ids=settings.trigger_channel_ids)
        client.use_cases = build_use_cases(
            client, repository, SystemClock(), settings.trigger_channel_ids
        )
        async with client:
            await client.start(settings.token)
    finally:
        await repository.close()


def main() -> None:
    settings = load_settings()
    discord.utils.setup_logging()
    try:
        asyncio.run(run(settings))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
