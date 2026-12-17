# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

A Discord bot, written in Python, that creates temporary voice channels for timed conversations. It follows the architecture of the sibling project `discord-create-new-channel-bot`. All ten features in `docs/Features.md` (the timed channel, muting, unmuting and banning speakers, and keeping the bot's messages in view) are built and tested with fakes, but the bot has not yet been run against a live Discord server. Read the specification in `docs/` before you design anything:

- `docs/Features.md`: the behaviour, the decisions made without the user, and the open questions.
- `docs/Architecture.md`: the hexagonal design you must follow, including the channel's phases.
- `docs/Technology.md`: the stack (Python, discord.py, aiosqlite, SQLite, python-dotenv, pytest).
- User docs: `README.md`, `docs/Configure.md` (Discord setup, permissions, `.env`), `docs/Install.md` (run locally) and `docs/Deploy.md` (systemd service on Ubuntu 20.04.6). Keep them in step when behaviour, settings or permissions change. The invite link in Configure.md encodes the permissions as the integer 281475267251216; `tests/test_settings.py` checks it.

## Commands

The project is managed with **uv**. Python 3.14 is pinned in `.python-version`.

```sh
uv sync                                       # create .venv and install dependencies
uv run main.py                                # run the bot (needs a .env file; see .env.example)
uv run pytest                                 # run all tests
uv run pytest tests/test_deadlines.py         # run one test file
uv run pytest -k "extend"                     # run tests whose names match
```

No linter or formatter is configured.

## Code layout

```
bot/core/domain/temp_channel.py   TempChannel, Phase, phase_after_deadline, the constants (USER_LIMIT,
                                  SETUP_TIME_LIMIT, DURATION_CHOICES, EXTENSION_TIME, EXTENSION_OFFER_TIME,
                                  CONVERSATION_ICON, NAME_MAX_LENGTH, TOPIC_MAX_LENGTH), conversation_name,
                                  total_minutes, minutes_left, progress_status, time_up_status, validation and
                                  check_can_start / check_can_extend / check_can_moderate
bot/core/domain/errors.py         DomainError types
bot/core/ports/driving/commands/  create_channel.py, conversation.py (Start, Extend, End), speakers.py (Mute,
                                  Unmute, Ban), housekeeping.py (HandleDeadline and its outcomes, RefreshStatus,
                                  SyncServerMute, CloseEmptyChannel, EndDeletedChannel, Reconcile)
bot/core/ports/driving/queries/   conversation.py: GetConversationSetup, ListOpenChannels; speakers.py: GetSpeakers
bot/core/ports/driven/            ChannelRepository (with advance, a compare-and-set, and the mute records),
                                  VoicePlatform (with VoiceConnection), Clock
bot/core/use_cases/               one folder per command or query; host_access.py, empty_channels.py,
                                  server_mutes.py (sync_server_mute)
bot/adapters/driving/discord/     client.py (events; per channel a deadline timer and a status loop), use_cases.py,
                                  rate_limits.py
bot/adapters/driving/discord/ui/  setup.py (prompt + popup), conversation.py (panel, offer, End/Extend and the
                                  speaker buttons), speakers.py (Mute/Unmute/Ban menus), panels.py (Panel,
                                  ChatPanels: messages kept at the bottom), restore.py (panels per phase after a
                                  restart), countdown.py (bars, redraw loop), messages.py (explain() for every
                                  DomainError)
bot/adapters/driven/              discord/voice_platform.py, sqlite/ (repository + dbscript.sql), system/clock.py
main.py                           composition root
tests/                            fakes.py (fake ports and FakeClock) + conftest.py; use cases tested with fakes
```

A new use case needs a driving port, an implementation folder, a field in `UseCases`, wiring in `main.build_use_cases`, and any new `DomainError` with a message in `ui/messages.explain` (`tests/test_messages.py` fails otherwise). Driving adapters import only driving ports, their request/result types and the domain's constants and `Phase`, never use case classes.

## Rules that are easy to break

- **The core stays pure.** `bot/core/` must not import `discord`, `sqlite3` or `aiosqlite`, nor read the time itself: use the `Clock` port.
- **Every phase change goes through `ChannelRepository.advance`** (compare-and-set on the phase). That is what makes a host's click and a timer that fire together safe. Never write a phase without it, and handle `False` by re-reading the channel.
- **Deadlines only move later.** The client's timer (`_follow_deadlines`) relies on it: it sleeps until the deadline it knows, and `HandleDeadline` returns `WaitUntil` with the new one. If you add a rule that moves a deadline earlier, the timer must be woken.
- **`HandleDeadline` marks a channel CLOSING before deleting it**, so a failed delete is retried (by the timer, or after a restart via `ListOpenChannels`).
- **StartConversation starts the timer before it changes Discord**, and turns a refused rename (`TryAgainLater`) into `discord_updated=False`: the host answered in time. It renames the channel to `conversation_name` ("⏱️<name>") and saves the topic, but does not set the status.
- **The status ("⏳ 12/30 min · <topic>", "⏰ Time's up · <topic>") is only ever set by `RefreshStatus`**, which returns when it next changes (whole minutes before the deadline) or `None`. The minutes passed are `total_minutes - minutes_left`, counted back from the deadline, so an extended conversation shows "30/35" from the click. The client's `watch_status` (re)starts the loop, replacing a running one; call it whenever the conversation changes (start, extend, time up, on_ready). `RefreshStatus` leaves the deadline moment itself to `HandleDeadline`. Changing only the status sends only `PUT /channels/{id}/voice-status`, which does not spend one of the two renames per 10 minutes.
- **Name and topic lengths leave room for the decoration:** `NAME_MAX_LENGTH` (98) + icon = 100, and `TOPIC_MAX_LENGTH` (486) + the longest prefix ("⏳ 55/55 min · ") = 500. They are derived from the formats, so change the formats in `temp_channel.py` and the limits follow.
- **Host checks live in the use cases** (`require_host`). Everyone in the channel can click the buttons. A host never mutes, unmutes or bans themselves (`check_can_moderate`).
- **Muting is Discord's server mute**, because a channel's Speak overwrite only applies when a member next joins. A server mute is server-wide, outlives the channel and can only be changed while the member is connected to voice. So the host's choice (`muted_speakers`, per channel) is kept apart from the server mutes the bot applied (`server_mutes`, per guild and member), and `sync_server_mute` reconciles one member: muted while in a channel whose host muted them, otherwise lifted if the bot applied it. A server mute the bot didn't record (a moderator's) is never touched. The client runs `SyncServerMute` on every voice channel change, and Reconcile runs it for every record. Record a server mute before applying it, and lift mutes before a step that disconnects members: `EndChannel` and `HandleDeadline` call `unmute_everyone` before deleting the channel.
- **Ban = deny Connect in the channel + disconnect.** Discord owns the ban; nothing is stored. `BanSpeaker` lifts a mute before disconnecting, while Discord still can, and disconnects only from that channel.
- **Discord owns current channel state** (name, status, members). The database keeps only the host, the created name, phase, deadline, chosen length and topic, and start/end times. The topic is stored because the status is rebuilt from it every minute and discord.py cannot read a status back.
- **No empty channel may be left behind.** `CreateChannel` deletes the new channel whenever a step after creating it fails.
- **Persistent views**: `SetupPromptView` (`timedconv:start`, `timedconv:cancel`), `ConversationView` (`timedconv:mute`, `timedconv:unmute`, `timedconv:ban`, `timedconv:end`) and `ExtensionOfferView` (`timedconv:extend`) are registered in `setup_hook`; their buttons act on `interaction.channel_id`. Custom IDs must stay unique across views. The speaker menus (`SpeakerMenu`) are ephemeral and not persistent: they expire after `MENU_TIMEOUT`.
- **Every message the bot posts in a channel's chat is a `Panel`, shown through `client.panels` (`ChatPanels`)**, never with `channel.send`. ChatPanels keeps the live panels at the bottom: `on_message` schedules a move (`bump_soon`, after `BUMP_DELAY`), which posts new copies (notifying nobody) and then deletes the old ones. `remove` deletes a panel, `retire` leaves it to scroll away, `forget` drops a deleted channel's. A deletion by someone else (`on_raw_message_delete`) gets the panel posted again. Showing, removing and moving take a per-channel lock. At most one panel of each `PanelKind` per channel.
- **Countdowns** are redrawn by editing the embed only, on whole steps before the deadline (setup 5 s, conversation 60 s, offer 5 s, extra time 15 s). Discord rate-limits edits, so don't redraw every second. `count_down` redraws through `Panel.redraw`, which edits whichever copy is current, and stops once the panel is removed.
- **After a restart** (`on_ready`, for channels `ChatPanels` doesn't track), the bot deletes its own messages among the channel's latest 100 (`delete_stale_messages`, needs Read Message History) and shows `restore.panels_for(channel)` without notifying, before it restarts the timers.

## discord.py details that matter here

- `Guild.create_voice_channel` sends an empty permission overwrite list, so `DiscordVoicePlatform` passes the category's overwrites explicitly; keep it that way, or channels in private categories become public.
- The popup's duration list is a `discord.ui.Select` inside a `discord.ui.Label` (discord.py 2.6+). Put `TextInput`s in a `Label` too: a `TextInput`'s own `label` is deprecated.
- discord.py 2.7 can set a voice channel's status (`channel.edit(status=...)`), which is used as the topic, but does not cache it.
- The client is created with `max_ratelimit_timeout=30`, which triggers discord.py bug #10559 (still open in 2.7.1). `rate_limits.py` patches it; `tests/test_rate_limits.py` fails once a discord.py release fixes it, and then the workaround should be deleted.
- The client uses only the `guilds`, `voice_states` and `guild_messages` intents, none privileged (not `message_content`: only that a message was posted matters). discord.py caches every member who is in a voice channel, and only them: a member who left voice needs `guild.fetch_member`.
- `Member.edit(mute=...)` and `move_to(None)` fail with error 40032 for a member not connected to voice; the platform adapter turns that into `False` or a no-op.

## Database

`bot/adapters/driven/sqlite/dbscript.sql` runs on every start (`IF NOT EXISTS` throughout) and has three tables: `temp_channels`, `muted_speakers` (deleted with the channel's end) and `server_mutes` (kept until the bot lifts the mute). A new table needs no migration. Rows are kept after the channel ends; queries for current channels must filter on `ended_at IS NULL`. A partial unique index on `host_id WHERE ended_at IS NULL` enforces one open channel per host. Deadlines are stored as ISO 8601 text in UTC. `CREATE TABLE IF NOT EXISTS` does not alter an existing database, so a new column must also go into `_ADDED_COLUMNS` in `channel_repository.py`, which `open()` adds to older databases (`topic` was added this way; `tests/test_sqlite_channel_repository.py` has the first release's schema).

## Configuration

`.env` (ignored by git): `DISCORD_TOKEN`, `TRIGGER_CHANNEL_IDS` (comma-separated, `main.parse_channel_ids`), and optionally `DATABASE_PATH` (default `bot.db`). Deployment target is Ubuntu 20.04.6, with Python provisioned by `uv python install`, not apt.
