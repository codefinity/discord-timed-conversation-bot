# Architecture

## Hexagonal architecture

The core holds the business logic and defines ports (interfaces) for everything it needs from outside. Adapters connect the core to the outside world:

```
Discord -> Driving adapters -> Core -> Driven adapters -> Discord, database, clock
```

The core never imports `discord` or a database driver.

## Driving adapters

All input comes from Discord, through discord.py. There is no REST API, because nothing outside Discord calls the bot. If something ever needs to, add a new driving adapter for it; the core does not change.

The Discord adapter (`adapters/driving/discord/`) calls the core only through driving ports:

- Event handlers (`client.py`):
  - A member joins or leaves a voice channel (`on_voice_state_update`). Besides creating and closing channels, it runs `SyncServerMute` for the member every time, so a speaker the host muted is muted in that channel and nowhere else.
  - An admin deletes a channel by hand (`on_guild_channel_delete`).
  - Someone posts in a channel's chat (`on_message`), or deletes a message (`on_raw_message_delete`): the bot's messages move below, or are posted again. Only that a message was posted is used, not what it says, so the bot doesn't need the privileged message content intent.
  - The bot connects (`on_ready`): it runs Reconcile, then, for each open channel, replaces its messages from before a restart and restarts its timers.
- Timers (`client.py`): two asyncio tasks per open channel.
  - The deadline timer sleeps until the channel's deadline and runs `HandleDeadline`. The core answers with what to do next: wait for a later deadline (`WaitUntil`), offer the host extra time (`OfferExtension`), or stop because the channel has ended (`None`).
  - The status loop runs `RefreshStatus`, which puts the minutes passed, out of all of them, in front of the topic in the channel's status and answers when that next changes, or `None` once it won't change until something happens. `watch_status` (re)starts it whenever the conversation changes: after `StartConversation`, after `ExtendConversation`, when `HandleDeadline` offers extra time, and in `on_ready`. Restarting replaces a running loop, so the status changes at once.
- UI (`ui/`): Discord embeds, buttons and popups (modals), one module per feature, kept apart from the event handlers. `setup.py` has the setup prompt and the Start Timed Conversation popup, `conversation.py` the conversation panel, the extension offer and the End buttons, `speakers.py` the menus behind the Mute, Unmute and Ban buttons, `countdown.py` the countdown bars and their redrawing, `panels.py` the keeping of the bot's messages at the bottom of the chat, `restore.py` the messages each phase shows after a restart, and `messages.py` the replies.

The bot's live messages in a channel's chat are panels (`panels.py`). A panel knows how to draw itself, its buttons and its countdown, so `ChatPanels` can post it again below new messages and delete the old copy, and its countdown redraws whichever copy is current. Showing, removing and moving a channel's panels take turns (a lock per channel), so a panel removed while it is being moved does not come back. Panels are kept in memory only: after a restart, the bot deletes its old messages and posts new panels from the core's state (`ListOpenChannels`).

Discord only lets a bot open a popup in reply to an interaction, such as a button click. Joining a voice channel is not an interaction. So the bot creates the channel with a temporary name ("<host>'s Channel"), and posts a button in it that opens the popup. For the same reason, when the bot creates no channel for a member, it tells them in the trigger channel's text chat, and deletes that message when they leave.

## Core

- `domain/`: the temporary channel entity, its `Phase`, the business rules (user limit 5, 2 minutes to start, the length choices, 5 extra minutes once, the "⏱️<name>" name, the "⏳ <passed>/<total> min · <topic>" status, a host never mutes or bans themselves) and the `DomainError` types.
- `ports/`: the interfaces that the core defines.
  - `driving/`: what the core offers to driving adapters, one port per use case with its request and result types, split into commands and queries.
  - `driven/`: what the core needs from outside.
    - `ChannelRepository`: saves and loads temporary channels, with their phase and deadline, whom each host muted, and the server mutes the bot must lift.
    - `VoicePlatform`: makes changes in Discord (create, rename and delete channels, set the status, move, server mute, ban and disconnect members) and reads a channel's name, who is in it, and where a member is connected.
    - `Clock`: the current time, so tests can control it. Unlike the other ports, it is not async, because it does no I/O.
- `use_cases/`: one folder per use case, split like the driving ports. `host_access.py`, `empty_channels.py` and `server_mutes.py` hold rules that several use cases share.

### The life of a channel

Each channel has a **phase** and a **deadline**, when that phase ends:

```
SETUP --(host starts it)--> RUNNING --(time up)--> TIME_UP --(host extends)--> EXTENDED
  |                                                   |                            |
  +--(2 minutes up)---------> CLOSING <--(offer up)---+------(extra time up)-------+
```

- `CreateChannel` saves the channel in `SETUP`, with a deadline 2 minutes away.
- `StartConversation` moves it to `RUNNING`, with a deadline 20 to 50 minutes away.
- `HandleDeadline` acts when a deadline passes: `RUNNING` becomes `TIME_UP`, with a deadline 1 minute away, and every other phase becomes `CLOSING`, after which the channel is deleted and its end recorded.
- `ExtendConversation` moves `TIME_UP` to `EXTENDED`, with a deadline 5 minutes after the click.
- `EndChannel` (the End buttons) and `CloseEmptyChannel` end the channel in any phase.

A deadline only ever moves later, so a timer that wakes at the old deadline and asks the core again is always in time. That is why the client never cancels or reschedules a timer: it follows what `HandleDeadline` tells it.

### Races

The host's click and the timer can arrive at the same moment, for example Extend just as the offer runs out. Every phase change goes through `ChannelRepository.advance`, which changes the phase only if it is still the one the use case saw, in a single step (one SQL `UPDATE ... WHERE phase = ?`). Only one of the two succeeds; the other looks at the channel again and answers accordingly. `HandleDeadline` marks a channel `CLOSING` before deleting it, so a host can no longer start or extend it while it is being deleted, and a failed delete is tried again, even after a restart.

Host-only use cases take the ID of the member who acted, load the channel from the repository, and refuse if that member is not the host. Everyone in the channel can see and click the buttons, so hiding buttons is not a check.

## Commands and queries

The core uses a light form of CQRS: use cases that change something (commands) are kept apart from use cases that only read (queries). There is no separate read database, no events and no command bus; the `UseCases` container given to the Discord client plays the part of a bus.

- Commands change Discord or the database. They return at most what the caller needs: `CreateChannel` the channel and its setup deadline, `StartConversation` what the conversation panel shows, `ExtendConversation` the new deadline, `HandleDeadline` what to do next, `RefreshStatus` when the status next changes. `MuteSpeaker`, `UnmuteSpeaker`, `BanSpeaker` and `SyncServerMute` return nothing.
- Queries never change anything, and return read models (frozen dataclasses defined with their port):
  - `GetConversationSetup` checks that the member may start the conversation now, and returns the length choices, so the UI can refuse before opening the popup and the popup's choices come from the core.
  - `ListOpenChannels` returns every open channel with its phase, deadline, host, length and topic, so the client can restart its timers and post its messages again after a restart.
  - `GetSpeakers` checks that the member hosts the channel, and returns whom they can mute, unmute and ban, for the speaker buttons' menus.

## Driven adapters

- Discord (`adapters/driven/discord/`): implements `VoicePlatform` with discord.py. It is kept apart from the event handlers, even though both use discord.py.
- SQLite (`adapters/driven/sqlite/`): implements `ChannelRepository` with aiosqlite, and owns the schema (`dbscript.sql`). It can be replaced with a Postgres adapter without any change to the core.
- System (`adapters/driven/system/`): implements `Clock` with the computer's clock.

## Composition root

`main.py` reads `.env`, builds the adapters, passes them to the use cases and starts the bot. It is the only file that knows which adapters are in use.

## Data ownership

Discord owns each channel's current state: its name, status and who is in it. The database stores only what Discord does not know:

- the host of each channel;
- when each channel started and ended;
- the name the channel was created with;
- the channel's phase and deadline, and the conversation length and topic the host chose;
- whom the host muted in their channel (`muted_speakers`);
- which members the bot has server muted and must unmute (`server_mutes`). Discord knows that a member is server muted, but not who muted them, and the bot must not lift a moderator's mute.

The topic is the bot's own: the status Discord holds is built from it and the minutes passed, and changes every minute. Discord does not let the bot read the status back, so the bot keeps the topic to rebuild it, including after a restart.

Do not copy Discord's current state into the database: a copy goes out of date as soon as someone changes the channel in Discord. Bans are an example: the bot denies the member Connect in the channel, and stores nothing. The bot's messages are another: after a restart, it finds its own among the channel's latest messages, rather than storing their IDs.

### Server mutes

A channel's Speak permission applies only when a member joins, so muting at once needs Discord's server mute. A server mute applies across the whole server, stays when the member leaves the channel, and can only be changed while the member is connected to voice. So the mute a host chose and the server mute the bot applies are kept apart:

- `muted_speakers` holds the host's choice. It ends with the channel.
- `server_mutes` holds the server mutes the bot applied, per server and member. It outlives the channel, because the bot may only be able to lift the mute long after.

`SyncServerMute` brings one member in line: server muted while they are in a channel whose host muted them, and not otherwise, if the bot applied the mute. It runs after Mute, Unmute and Ban, whenever a member joins, leaves or moves between voice channels, and in Reconcile for every member with a record. `BanSpeaker` lifts the mute before it disconnects the member, and `EndChannel` and `HandleDeadline` lift every mute in the channel before they delete it (`unmute_everyone`), while Discord can still do it.

## Keeping Discord and the database in step

The two can disagree: the bot may be offline when a channel empties or a deadline passes, an admin may delete a channel by hand, or the bot may stop between creating a channel and saving it.

- Reconcile: when the bot connects, it records the end of open channels that no longer exist in Discord, and deletes open channels that are empty. It brings every server mute up to date, as muted speakers may have left or come back meanwhile. Then it restarts the deadline timers and status loops of the channels that are left; deadlines that passed meanwhile are acted on at once.
- Schema changes: `dbscript.sql` only creates what is missing. A new table is created in an existing database as it is; a column added later to an existing table is added when the bot starts (`_ADDED_COLUMNS` in the SQLite adapter).
- When an admin deletes a channel by hand, the bot records its end.
- When creating a channel: create it in Discord, save its row, then move the host in. If saving fails, delete the Discord channel. If the host has left the trigger channel by then, delete the new channel and record its end, because the clean-up only runs when someone leaves a channel.
- A member hosts one channel at a time. If the open channel they host is empty or gone, creating a new channel closes it first, so a stale row never blocks them. A unique index on the host of open channels enforces the rule in the database too.

## Folder layout

```
bot/
  core/
    domain/            # TempChannel, Phase, business rules, errors
    ports/
      driving/
        commands/      # create_channel.py, conversation.py, speakers.py, housekeeping.py
        queries/       # conversation.py, speakers.py
      driven/          # ChannelRepository, VoicePlatform, Clock
    use_cases/         # host_access.py, empty_channels.py and server_mutes.py, shared by use cases
      commands/        # one folder per command
      queries/         # one folder per query
  adapters/
    driving/
      discord/         # event handlers and timers, and the UseCases the client is given
        ui/            # setup.py, conversation.py, speakers.py, panels.py, restore.py, countdown.py, messages.py
    driven/
      discord/         # VoicePlatform implementation
      sqlite/          # ChannelRepository implementation, dbscript.sql
      system/          # Clock implementation
main.py                # composition root
```
