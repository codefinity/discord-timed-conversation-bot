"""The Discord client: receives events from Discord and hands them to the core (driving adapter).

It also keeps two timers per open channel: one waits for the channel's
deadline and lets the core (HandleDeadline) decide what happens then, and one
keeps the minutes that have passed in the channel's status (RefreshStatus).
And it keeps the bot's messages at the bottom of each channel's chat (ui/panels.py).
"""

import asyncio
import logging
from collections.abc import Awaitable
from datetime import datetime, timedelta

import discord

from bot.adapters.driving.discord.rate_limits import refuse_early_only_when_exhausted
from bot.adapters.driving.discord.ui.conversation import (
    ConversationView,
    ExtensionOfferView,
    extension_offer,
)
from bot.adapters.driving.discord.ui.messages import creation_failure, creation_refusal
from bot.adapters.driving.discord.ui.panels import ChatPanels, delete_stale_messages
from bot.adapters.driving.discord.ui.restore import panels_for
from bot.adapters.driving.discord.ui.setup import SetupPromptView, setup_prompt
from bot.adapters.driving.discord.use_cases import UseCases
from bot.core.domain.errors import DomainError, NotInTriggerChannel, TryAgainLater
from bot.core.ports.driving.commands.create_channel import CreateChannelRequest
from bot.core.ports.driving.commands.housekeeping import OfferExtension, WaitUntil
from bot.core.ports.driving.queries.conversation import OpenChannel

log = logging.getLogger(__name__)

# The shortest wait discord.py allows before it raises RateLimited instead of
# waiting, for example 10 minutes for a third rename. See voice_platform.py.
# rate_limits.py works around a discord.py bug this setting triggers.
MAX_RATE_LIMIT_WAIT = 30.0

# If acting on a deadline fails, for example because Discord refuses to delete
# the channel, the timer tries again after this long, this many times in all.
DEADLINE_RETRY_DELAY = timedelta(seconds=30)
DEADLINE_ATTEMPTS = 5

# The same for the channel's status, which is less urgent: a status that could
# not be set is set at the next try, or at the next minute.
STATUS_RETRY_DELAY = timedelta(seconds=60)
STATUS_ATTEMPTS = 5


class TimedConversationClient(discord.Client):
    def __init__(self, *, trigger_channel_ids: frozenset[int]) -> None:
        intents = discord.Intents.none()
        intents.guilds = True  # channels and categories
        intents.voice_states = True  # who joins and leaves voice channels
        # That someone posted in a channel's chat, so the bot's messages move
        # below. Not what they wrote: that would need the privileged
        # message content intent.
        intents.guild_messages = True
        refuse_early_only_when_exhausted()
        super().__init__(intents=intents, max_ratelimit_timeout=MAX_RATE_LIMIT_WAIT)
        self.trigger_channel_ids = trigger_channel_ids
        self._use_cases: UseCases | None = None
        # The notice posted in a trigger channel for a member who got no channel
        # there, so it can be removed when they leave. A member is in one voice
        # channel at a time, so they have at most one notice. Notices posted
        # before a restart are not tracked.
        self._notices: dict[int, discord.Message] = {}
        # One timer per open channel, waiting for its deadline. The deadlines
        # are in the database, so on_ready starts them again after a restart.
        self._timers: dict[int, asyncio.Task[None]] = {}
        # One loop per channel whose conversation has started, keeping the
        # minutes that have passed in its status.
        self._status_loops: dict[int, asyncio.Task[None]] = {}
        # The bot's messages in each channel's chat, with their countdowns.
        self.panels = ChatPanels()

    # The use cases need a VoicePlatform, which needs this client, so main.py
    # sets them after creating the client instead of passing them in.
    @property
    def use_cases(self) -> UseCases:
        if self._use_cases is None:
            raise RuntimeError("main.py must set use_cases before the bot starts")
        return self._use_cases

    @use_cases.setter
    def use_cases(self, use_cases: UseCases) -> None:
        self._use_cases = use_cases

    async def setup_hook(self) -> None:
        # Handle clicks on every prompt, panel and offer, including those
        # posted before a restart.
        self.add_view(SetupPromptView())
        self.add_view(ConversationView())
        self.add_view(ExtensionOfferView())

    async def on_ready(self) -> None:
        for channel_id in sorted(self.trigger_channel_ids):
            channel = self.get_channel(channel_id)
            if isinstance(channel, discord.VoiceChannel):
                log.info("Watching trigger channel %r in %r", channel.name, channel.guild.name)
            else:
                log.error(
                    "Trigger channel %s in TRIGGER_CHANNEL_IDS is not a voice channel the bot can see",
                    channel_id,
                )
        # Channels may have emptied or been deleted, and muted speakers moved,
        # while the bot was offline.
        await _log_failure("reconcile channels", self.use_cases.reconcile.execute())
        # Then show the messages of the channels that are left, and watch their
        # deadlines. Those that passed while the bot was offline are acted on at once.
        await _log_failure("restart the timers", self._restore_all())

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        before_id = before.channel.id if before.channel is not None else None
        after_id = after.channel.id if after.channel is not None else None
        if before_id == after_id:
            return  # Muted, deafened, started a stream...: they did not move.

        if not member.bot:
            if before_id in self.trigger_channel_ids:
                await self._remove_notice(member.id)
            if after_id in self.trigger_channel_ids and isinstance(after.channel, discord.VoiceChannel):
                await self._create_channel(member, after.channel)

        # A speaker the host muted is muted in their channel, and nowhere else.
        await _log_failure(
            "update a server mute",
            self.use_cases.sync_server_mute.execute(member.guild.id, member.id),
        )

        if before_id is not None:
            await _log_failure(
                "close an empty channel", self.use_cases.close_empty_channel.execute(before_id)
            )

    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        self.panels.forget(channel.id)  # Its messages went with it.
        await _log_failure(
            "record a deleted channel", self.use_cases.end_deleted_channel.execute(channel.id)
        )

    async def on_message(self, message: discord.Message) -> None:
        # Keep the bot's messages below everyone else's. Its own new
        # messages are already at the bottom.
        if self.user is not None and message.author.id == self.user.id:
            return
        self.panels.bump_soon(message.channel.id)

    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        # Someone deleted one of the bot's messages: it is posted again.
        self.panels.message_deleted(payload.channel_id, payload.message_id)

    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent) -> None:
        for message_id in payload.message_ids:
            self.panels.message_deleted(payload.channel_id, message_id)

    async def _create_channel(self, member: discord.Member, trigger: discord.VoiceChannel) -> None:
        """Create a channel named after a member who joined a trigger channel, and move them in."""
        request = CreateChannelRequest(
            guild_id=member.guild.id,
            member_id=member.id,
            member_name=member.display_name,
            trigger_channel_id=trigger.id,
        )
        try:
            created = await self.use_cases.create_channel.execute(request)
        except NotInTriggerChannel:
            return  # They left before their channel was ready, and it was deleted.
        except DomainError as error:
            if isinstance(error, TryAgainLater):
                log.warning(
                    "Discord refuses to create more channels in %r for %.0f seconds",
                    member.guild.name,
                    error.retry_after,
                )
            await self._post_notice(member, trigger, creation_refusal(error))
            return
        except Exception as error:
            log.exception("Could not create a channel for %s", member)
            await self._post_notice(member, trigger, creation_failure(error))
            return

        channel = self.get_channel(created.channel_id)
        try:
            if not isinstance(channel, discord.VoiceChannel):
                raise LookupError(f"Voice channel {created.channel_id} not found")
            await self.panels.show(channel, setup_prompt(member.id, created.deadline))
        except (discord.HTTPException, LookupError):
            log.exception(
                "Could not post the setup prompt in channel %s, which will be deleted "
                "when its setup time runs out",
                created.channel_id,
            )
        # The timer runs whether or not the prompt could be posted: a channel
        # whose conversation has not started in time is deleted either way.
        self._watch_deadlines(created.channel_id, created.deadline)

    # --- Timers -------------------------------------------------------------------

    async def _restore_all(self) -> None:
        for channel in await self.use_cases.list_open_channels.execute():
            # Before the timer starts, which may at once offer extra time.
            await _log_failure("show a channel's messages again", self._restore_panels(channel))
            self._watch_deadlines(channel.channel_id, channel.deadline)
            # Statuses are not kept up to date while the bot is offline.
            self.watch_status(channel.channel_id)

    async def _restore_panels(self, open_channel: OpenChannel) -> None:
        """Replace the channel's messages from before a restart with live ones.

        On a reconnect without a restart, the panels are still there and kept.
        """
        if self.panels.tracks(open_channel.channel_id) or self.user is None:
            return
        channel = self.get_channel(open_channel.channel_id)
        if not isinstance(channel, discord.VoiceChannel):
            return
        await delete_stale_messages(channel, self.user.id)
        for panel in panels_for(open_channel, channel.name):
            await self.panels.show(channel, panel, notify=False)

    def _watch_deadlines(self, channel_id: int, deadline: datetime) -> None:
        """Start the channel's timer, unless it already has one (on_ready runs again on reconnect)."""
        running = self._timers.get(channel_id)
        if running is not None and not running.done():
            return
        _keep(self._timers, channel_id, asyncio.create_task(self._follow_deadlines(channel_id, deadline)))

    def watch_status(self, channel_id: int) -> None:
        """Bring the minutes that have passed, in the channel's status, up to date now, and keep them so.

        Call it whenever the conversation changes: once it starts, when its
        time is up, and when the host takes the extra time. A loop already
        running for the channel is replaced, so the status changes at once.
        """
        running = self._status_loops.get(channel_id)
        if running is not None and not running.done():
            running.cancel()
        _keep(self._status_loops, channel_id, asyncio.create_task(self._follow_status(channel_id)))

    async def _follow_status(self, channel_id: int) -> None:
        """Refresh the channel's status each time the core says it changes, until it says it won't."""
        failures = 0
        while True:
            try:
                next_change = await self.use_cases.refresh_status.execute(channel_id)
            except Exception:
                failures += 1
                if failures >= STATUS_ATTEMPTS:
                    log.exception(
                        "Could not set the status of channel %s; giving up after %s attempts",
                        channel_id,
                        failures,
                    )
                    return
                log.warning("Could not set the status of channel %s", channel_id, exc_info=True)
                next_change = discord.utils.utcnow() + STATUS_RETRY_DELAY
            else:
                failures = 0
                if next_change is None:
                    return
            await asyncio.sleep(max(0.0, (next_change - discord.utils.utcnow()).total_seconds()))

    async def _follow_deadlines(self, channel_id: int, deadline: datetime) -> None:
        """Wait for each of the channel's deadlines in turn, and let the core act on each.

        The core says when the next deadline is. The host can only move a
        deadline later (starting the conversation, taking the extra time), so
        waking at the old one and asking the core again is always in time.
        """
        failures = 0
        while True:
            await asyncio.sleep(max(0.0, (deadline - discord.utils.utcnow()).total_seconds()))
            try:
                outcome = await self.use_cases.handle_deadline.execute(channel_id)
            except Exception:
                failures += 1
                if failures >= DEADLINE_ATTEMPTS:
                    log.exception(
                        "Could not act on the deadline of channel %s; giving up after %s attempts",
                        channel_id,
                        failures,
                    )
                    return
                log.warning(
                    "Could not act on the deadline of channel %s; trying again", channel_id, exc_info=True
                )
                deadline = discord.utils.utcnow() + DEADLINE_RETRY_DELAY
                continue

            failures = 0
            match outcome:
                case WaitUntil(deadline=next_deadline):
                    deadline = next_deadline
                case OfferExtension(host_id=host_id, deadline=next_deadline):
                    self.watch_status(channel_id)  # "Time's up" in front of the topic
                    await self._offer_extension(channel_id, host_id, next_deadline)
                    deadline = next_deadline
                case None:
                    return  # The channel has ended.

    async def _offer_extension(self, channel_id: int, host_id: int, deadline: datetime) -> None:
        channel = self.get_channel(channel_id)
        try:
            if not isinstance(channel, discord.VoiceChannel):
                raise LookupError(f"Voice channel {channel_id} not found")
            await self.panels.show(channel, extension_offer(host_id, deadline))
        except (discord.HTTPException, LookupError):
            # The channel is deleted when the offer runs out, as if the host
            # had not taken it.
            log.exception("Could not post the offer of extra time in channel %s", channel_id)

    # --- Notices in trigger channels -----------------------------------------------

    async def _post_notice(self, member: discord.Member, trigger: discord.VoiceChannel, text: str) -> None:
        """Tell a member why they got no channel, in the trigger channel's text chat.

        Joining a voice channel is not an interaction, so the bot cannot reply
        to them alone. The notice mentions them, and is deleted when they leave.
        """
        try:
            message = await trigger.send(
                f"{member.mention} {text}", allowed_mentions=discord.AllowedMentions(users=[member])
            )
        except discord.HTTPException:
            log.exception("Could not post a notice in %r", trigger.name)
            return

        await self._remove_notice(member.id)  # In case an older one is still there.
        self._notices[member.id] = message
        if member.id not in trigger.voice_states:
            # They left while the notice was being posted.
            await self._remove_notice(member.id)

    async def _remove_notice(self, member_id: int) -> None:
        message = self._notices.pop(member_id, None)
        if message is None:
            return
        try:
            await message.delete()
        except discord.NotFound:
            pass  # Already deleted.
        except discord.HTTPException:
            log.warning("Could not delete the notice %s", message.id, exc_info=True)


def _keep(tasks: dict[int, asyncio.Task[None]], channel_id: int, task: asyncio.Task[None]) -> None:
    """Keep the channel's task in tasks until it finishes, unless another has replaced it by then.

    asyncio keeps only weak references to tasks, so they must be kept somewhere.
    """
    tasks[channel_id] = task

    def forget(finished: asyncio.Task[None]) -> None:
        if tasks.get(channel_id) is finished:
            del tasks[channel_id]

    task.add_done_callback(forget)


async def _log_failure(what: str, work: Awaitable[None]) -> None:
    """Run one piece of work, logging a failure so the next piece still runs."""
    try:
        await work
    except Exception:
        log.exception("Could not %s", what)
