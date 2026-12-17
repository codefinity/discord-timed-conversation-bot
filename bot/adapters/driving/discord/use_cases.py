"""The use cases the Discord adapter calls, each typed by its driving port.

main.py builds the implementations and hands them to the client. Commands
change something; queries only read.
"""

from dataclasses import dataclass

from bot.core.ports.driving.commands.conversation import (
    EndChannelUseCase,
    ExtendConversationUseCase,
    StartConversationUseCase,
)
from bot.core.ports.driving.commands.create_channel import CreateChannelUseCase
from bot.core.ports.driving.commands.housekeeping import (
    CloseEmptyChannelUseCase,
    EndDeletedChannelUseCase,
    HandleDeadlineUseCase,
    ReconcileUseCase,
    RefreshStatusUseCase,
    SyncServerMuteUseCase,
)
from bot.core.ports.driving.commands.speakers import (
    BanSpeakerUseCase,
    MuteSpeakerUseCase,
    UnmuteSpeakerUseCase,
)
from bot.core.ports.driving.queries.conversation import (
    GetConversationSetupUseCase,
    ListOpenChannelsUseCase,
)
from bot.core.ports.driving.queries.speakers import GetSpeakersUseCase


@dataclass(frozen=True)
class UseCases:
    # --- Commands ---
    # Features 1 to 6: the channel and its conversation
    create_channel: CreateChannelUseCase
    start_conversation: StartConversationUseCase
    extend_conversation: ExtendConversationUseCase
    end_channel: EndChannelUseCase  # the End buttons
    # Features 7 to 9: the host's speaker buttons
    mute_speaker: MuteSpeakerUseCase
    unmute_speaker: UnmuteSpeakerUseCase
    ban_speaker: BanSpeakerUseCase
    # Timers and housekeeping
    handle_deadline: HandleDeadlineUseCase
    refresh_status: RefreshStatusUseCase  # the minutes passed in front of the topic
    sync_server_mute: SyncServerMuteUseCase  # whenever a member moves between voice channels
    close_empty_channel: CloseEmptyChannelUseCase
    end_deleted_channel: EndDeletedChannelUseCase
    reconcile: ReconcileUseCase

    # --- Queries ---
    get_conversation_setup: GetConversationSetupUseCase  # what the setup popup offers
    list_open_channels: ListOpenChannelsUseCase  # the timers and messages to restart after the bot starts
    get_speakers: GetSpeakersUseCase  # what the speaker buttons' menus offer
