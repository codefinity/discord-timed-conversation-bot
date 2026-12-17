# Features of the bot

## 1. Create a temporary voice channel

When a member joins one of the voice channels whose IDs are listed in the `.env` file (the **trigger channels**), the bot:

a. Creates a voice channel called "<member>'s Channel", with the member's name in the server (for example "Nikhil's Channel"), in that trigger channel's category and with that category's permissions.
b. Moves the member into it and makes them its **host**.
c. Records when the channel started.

There can be any number of trigger channels, in one category or several, and in one server or several (`TRIGGER_CHANNEL_IDS`, separated by commas).

A member can host only one channel at a time. If they already host a channel that still has people in it, the bot creates no channel, and tells them so in the trigger channel's text chat, with a link to their channel. The message is deleted when they leave the trigger channel. If their old channel has nobody in it, or no longer exists, the bot closes it and creates the new one.

Discord limits how many channels a bot can create in a server in about a day (a few thousand). If the limit is reached, the bot creates no channel, and tells the member in the trigger channel's text chat when they can try again.

## 2. Two minutes to start the conversation

Right after creating the channel, the bot posts a message in the channel's text chat that mentions the host and asks them to start the conversation: to choose the channel's name and topic, and how long to talk. The message has:

- a **visual countdown** of 2 minutes: a bar of 10 squares and the time left (2:00, 1:55, ...), redrawn every 5 seconds. The bar shrinks as time runs out, and turns from green to yellow (from 1:00) to red (from 0:20);
- the time at which the channel will be deleted;
- a **Start Timed Conversation** button, and a red **End Channel** button that deletes the channel at once.

Only the host can use the buttons; anyone else who clicks gets a private refusal.

If the host has not started the conversation within 2 minutes of the channel's creation, the bot deletes the channel, which disconnects everyone in it, and records its end.

## 3. Start Timed Conversation

The **Start Timed Conversation** button opens a popup with:

a. **Channel Name**: required, 1 to 98 characters (see below).
b. **Topic**: required, 1 to 486 characters (see below).
c. **Time Duration For Discussion**: a list with 20, 30, 40 and 50 minutes. Required.

Discord labels the popup's button "Submit"; a bot cannot change it. Discord only lets a bot open a popup in reply to a click, not when someone joins a voice channel, which is why the button is needed.

When the host submits the popup within the 2 minutes, the bot renames the channel (see "The channel's name" below), shows the minutes passed and the topic under it (see "The minutes passed, in front of the topic"), deletes the message from feature 2 and posts a **conversation panel**: the name, the topic, the host, the length, the time it ends, and a countdown, redrawn every minute. The panel has a red **End Conversation** button for the host.

The conversation starts as soon as the host submits the popup in time, even if Discord then refuses to rename the channel (it allows two renames every 10 minutes). The host is told if that happens.

### The channel's name

The bot puts ⏱️ in front of the name the host chose, such as **⏱️Book club**. An ⏱️ the host types in front is dropped, so a name never starts with two. Discord allows names of up to 100 characters, so the host's part may be up to 98: room is kept for the icon. Until the conversation starts, the channel keeps its first name, "<member>'s Channel".

### The minutes passed, in front of the topic

Discord voice channels have no topic, so the topic is shown as the channel's status, which Discord shows under the channel's name in the channel list. The bot puts the minutes that have passed, out of all of them, in front of it:

- while the conversation runs: **⏳ 12/30 min · Book club topic**. It changes as each whole minute passes, so a 30-minute conversation shows "0/30 min" for its first minute and "29/30 min" for its last;
- while the extra time is offered (feature 5): **⏰ Time's up · Book club topic**;
- once the host has taken the extra time, the total includes it and the count carries on from the length chosen: "30/35 min" for the first of the 5 extra minutes, "34/35 min" for the last. The extra time runs from the host's click, so the moments the offer was open aren't counted.

Discord allows a status of up to 500 characters, so the topic may be up to 486: room is kept for the longest count in front of it ("⏳ 54/55 min · "). Changing the status doesn't count against Discord's limit of two renames every 10 minutes. The bot keeps the topic in its database, because Discord doesn't let it read the status back, so after a restart it carries on updating the status.

## 4. Five people at most

Each channel is created with a user limit of 5. The limit counts everyone in the channel, the host included. Discord lets members with the Move Members permission, such as moderators, join a full channel anyway.

## 5. Five more minutes

When the conversation's time is up, the bot posts a message that mentions the host, says the time is up, and offers **Extend by 5 minutes**. The offer has its own countdown of 1 minute (redrawn every 5 seconds); the conversation goes on meanwhile.

- If the host clicks the button within that minute, the conversation gets 5 more minutes from the click. The offer is replaced by a countdown of the extra time, with an End Conversation button, and the status counts the extra time in, such as "⏳ 30/35 min".
- If they don't, the bot deletes the channel when the minute is up.

Only the host can take the extra time, and only once.

## 6. The end

When the extra time is up, the bot deletes the channel, which disconnects everyone in it, and records its end.

## 7. Mute a speaker

Under the conversation panel, and under the countdown of the extra time, the host has three buttons: **Mute**, **Unmute** and **Ban**. Each one shows the host, and only them, a menu of the members it can act on. Picking a member acts at once, and the menu is replaced by what was done, such as "🔇 Muted **Sam**." Anyone else who clicks a button is refused, in a reply only they see. The host can't act on themselves. A menu works for 2 minutes; after that, the host clicks the button again.

**Mute** lists the members in the channel whom the host hasn't muted. A muted speaker:

- is muted at once. They can't speak, whatever their own settings, and Discord shows a muted microphone by their name;
- stays muted in the channel if they leave and come back, until the host unmutes them or the channel ends;
- is not muted anywhere else.

How it works: Discord applies a channel's Speak permission only when a member joins the channel, so a mute that works at once has to be Discord's **server mute**. A server mute applies across the whole server and stays when the member leaves the channel, so the bot lifts it as soon as the muted speaker is in another voice channel, and just before it deletes the channel at the end. Discord can't change the mute of a member who isn't connected to voice: if the speaker disconnects altogether, the bot lifts the mute the moment they next join a voice channel in the server. The bot keeps a record of the server mutes it applied, so this works after a restart too.

A server mute that someone else applied, such as a moderator, is left alone: the bot doesn't lift it, and Unmute doesn't remove it.

## 8. Unmute a speaker

**Unmute** lists the members the host has muted, including those who have left the channel, marked "Not in the channel now". An unmuted speaker can speak again at once. A speaker unmuted while away isn't muted when they come back.

## 9. Ban a speaker

**Ban** lists the members in the channel. A banned speaker is disconnected at once, and can't join the channel again while it lasts: the bot denies them the Connect permission in that channel. The ban ends with the channel, and doesn't affect other channels or the server.

A muted speaker who is banned is unmuted first, while they are still connected, so the server mute doesn't follow them.

Members with the **Administrator** permission ignore a channel's permissions, so a banned administrator can join again.

## 10. The bot's messages stay in view

The bot's live messages stay at the bottom of the channel's text chat, below whatever members post, so the countdown and the buttons are always in view:

- while the host can start the conversation: the message asking them to start (feature 2);
- while the conversation runs: the conversation panel (feature 3);
- while the extra time is offered: the conversation panel, and the offer below it (feature 5);
- during the extra time: its countdown, with the host's buttons. The conversation panel then stays where it is, and scrolls away as members post.

Discord can't pin a message to the bottom of a chat. So when someone posts in the channel, the bot posts its messages again below, and deletes the old copies: 3 seconds after the first new message, so a burst of messages moves them once. The new copies notify nobody: only the first copy of the offer mentions the host. The countdowns carry on in the new copies. If someone deletes one of the bot's messages, the bot posts it again in the same way.

After a restart, the bot deletes its messages from before (it looks among the channel's latest 100) and posts live ones in their place, with countdowns that move again.

## Housekeeping

- When everyone has left a channel, the bot deletes it straight away and records its end.
- If an admin deletes a channel by hand, the bot records its end.
- The deadlines (the 2 minutes, the conversation's end, the offer and the extra time) are kept in the database. If the bot restarts, it carries on where it was. A deadline that passed while it was offline is acted on as soon as it starts: for example, a channel whose 2 minutes ran out is deleted, and a conversation whose time ran out is offered its 5 minutes. Its messages are posted again, with live countdowns (feature 10).
- If the bot is offline when a channel empties, it deletes the channel when it starts again.

## Decisions made while building the bot

These were not in the request. Change them in `bot/core/domain/temp_channel.py` (constants) or ask for a different rule.

- **How long the extension is offered:** 1 minute (`EXTENSION_OFFER_TIME`). The request said to offer it after the time has elapsed, but not how long to wait for an answer.
- **When the 5 extra minutes start:** when the host clicks, so they get all 5 (not from the end of the conversation).
- **Who can extend:** only the host, like every other button.
- **Early end:** the host can end the channel at any time with End Channel or End Conversation.
- **One channel per host**, and empty channels are deleted straight away, as in the bot this one is based on.
- **The name's icon** is added only once the conversation starts. The first name stays "<member>'s Channel", as the first request asked.
- **The minutes passed** are shown in the channel's status, the line under the name in the channel list, in whole minutes: a minute counts once it has fully passed. The status is updated once a minute rather than every few seconds, to stay well within Discord's limits. The conversation panel shows the exact time left, as a bar and a clock.
- **The total after an extension** includes the 5 extra minutes ("30/35 min"), rather than the count going past the length chosen ("32/30 min").
- **Who can mute, unmute and ban:** only the host, like every other button, and never themselves.
- **Ban** bans the member from this channel only, not from the server: a conversation's host shouldn't be able to remove someone from the whole server.
- **A mute belongs to the channel:** a muted speaker who leaves and comes back is muted again, so leaving isn't a way around it.
- **No notice in the chat:** only the host is told what was done. Everyone sees the muted microphone by a muted speaker's name.
- **Where the speaker buttons are:** on the conversation panel and the extra time's countdown, but not on the message asking the host to start, since the conversation hasn't started then.
- **How the messages stay in view:** posted again below new messages, 3 seconds after the first one (`BUMP_DELAY` in `ui/panels.py`). Sooner would run into Discord's limit of 5 messages every 5 seconds in a channel when members post quickly.
- **Which messages stay in view during the extra time:** only its countdown, which has the same buttons as the conversation panel. Keeping both would show the panel's "Time's up" next to a running countdown.

## Open questions

- If the host leaves while guests stay, nobody can take the extra time, so the channel is deleted a minute after the conversation's time is up. Should a guest be able to extend, or should the host role pass to another member?
- Should the bot warn the channel shortly before the conversation's time is up (for example, at 5 minutes left)?
- Should the host be able to lift a ban? At the moment it lasts until the channel ends.
- Should the channel's chat be told when someone is muted or banned?
