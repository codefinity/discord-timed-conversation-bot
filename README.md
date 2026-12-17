# Timed conversation bot for Discord

This Discord bot gives members their own voice channel for a conversation with a time limit. A member joins a "create" voice channel, and the bot creates a channel for them, moves them into it and makes them its host. The host has 2 minutes to start the conversation: they choose the channel's name, its topic and how long to talk. When the time is up, the host can add 5 minutes, once, and then the bot deletes the channel.

## How it works

1. A member joins a **trigger channel**, one of the voice channels you choose. The bot creates a voice channel called "<their name>'s Channel" in that trigger channel's category, with the category's permissions and room for **5 people**. It moves the member in and makes them its host.
2. In the new channel's text chat, the bot posts a message that asks the host to start the conversation, with a **2-minute countdown**: a bar of coloured squares that shrinks and turns from green to yellow to red, next to the time left, redrawn every 5 seconds. If the host doesn't start the conversation in time, the bot deletes the channel.
3. The host clicks **Start Timed Conversation**. A popup asks for the **Channel Name**, the **Topic** and the **Time Duration For Discussion**: 20, 30, 40 or 50 minutes. All three are required. The bot renames the channel with ⏱️ in front, such as **⏱️Book club**, and replaces the message with a panel that counts down the conversation. Under the channel's name, the channel list shows the minutes passed out of the total, in front of the topic, such as **⏳ 12/30 min · Dune**, updated every minute.
4. When the time is up, the bot mentions the host and offers **Extend by 5 minutes**, for 1 minute; the channel list shows **⏰ Time's up** in front of the topic. The conversation goes on meanwhile. If the host takes it, they get 5 more minutes from the click, with a new countdown.
5. When the extra time is up, or the offer runs out, the bot deletes the channel, which disconnects everyone in it.

During the conversation, the host can **Mute**, **Unmute** or **Ban** a speaker with the buttons under the panel: each one shows the host a menu of members to choose from. A muted speaker can't speak in the channel until the host unmutes them, even if they leave and come back. A banned speaker is disconnected, and can't join the channel again while it lasts.

The bot's messages, with their countdowns and buttons, stay at the bottom of the channel's text chat: when members post, the bot posts them again below, a few seconds later.

At any time, the host can click **End Channel** or **End Conversation** to delete the channel straight away. Everyone in the channel sees the buttons, but only the host can use them; anyone else who clicks gets a refusal that only they can see. When everyone has left, the bot deletes the channel.

You can have several trigger channels, for example one per category, or one in each server the bot is in. Each one creates channels in its own category.

## Limitations

- A member can host only one channel at a time. If they leave their channel while others stay in it, they can't create a new one until it ends.
- Only the host can extend the conversation. If the host has left, the channel is deleted a minute after the time is up.
- Muting uses Discord's server mute, the only mute that works at once. The bot lifts it as soon as the speaker is in another voice channel. Discord can only unmute members who are connected to voice, so a muted speaker who disconnects stays server muted until they next join a voice channel in the server, when the bot unmutes them at once.
- A ban lasts until the channel ends; the host can't lift it. Server administrators ignore it.
- The conversation can be extended once.
- The bot keeps every deadline in its database, so a restart doesn't lose them: the minutes passed under the channel's name carry on, and the bot replaces its messages in the chat with live ones.
- To keep its messages in view, the bot posts them again after members post, so the chat holds a new copy of them every few seconds while people are talking. The old copies are deleted.
- The channel's name and topic have room kept for the ⏱️ and the minutes passed, so the host can type up to 98 characters for the name and 486 for the topic.
- Discord limits how many channels a bot can create in each server in about a day, to a few thousand. If a server ever reaches it, members who join a trigger channel are told when they can try again.

## What the bot stores

The bot keeps a small SQLite database with one row for each channel it created. Each row holds the channel's ID, the server's ID, the host's user ID, the name the channel was created with (such as "Nikhil's Channel"), where its conversation is and when that part ends, the length and topic the host chose, and when the channel started and ended. Rows are kept after their channel ends. While a channel is open, the bot also keeps the user IDs of the members its host muted, and it keeps the user IDs of the members it has server muted until it has unmuted them. The bot does not store messages, who else was in a channel, or whom a host banned (Discord keeps the ban with the channel).

## Getting started

1. [Configure](docs/Configure.md): create the bot in Discord, invite it to your server, set up the trigger channels and fill in the `.env` file.
2. [Install](docs/Install.md): install the bot on your own computer and run it there.
3. [Deploy](docs/Deploy.md): run the bot as a service on an Ubuntu 20.04.6 LTS server.

## Development

The project uses [uv](https://docs.astral.sh/uv/) and Python 3.14.

```sh
uv sync          # install Python 3.14 if needed, and the dependencies
uv run pytest    # run the tests (they don't connect to Discord)
uv run main.py   # run the bot (needs a .env file)
```

These documents describe the design:

- [Features](docs/Features.md): what the bot does, the decisions made while building it, and the questions still open.
- [Architecture](docs/Architecture.md): the hexagonal design that the code follows.
- [Technology](docs/Technology.md): the libraries and tools used.
