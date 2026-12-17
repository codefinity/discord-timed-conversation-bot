# Configure

This guide covers everything the bot needs before it can run. You create the bot in Discord, invite it to your server, set up one or more trigger channels, and fill in the `.env` file. Then follow [Install](Install.md) to run the bot on your computer, or [Deploy](Deploy.md) to run it on a server.

## 1. Create the bot in Discord

1. Open the [Discord Developer Portal](https://discord.com/developers/applications) and sign in.
2. Click **New Application** and give it a name. Members will see this name on the bot. Click **Create**.
3. On the **General Information** page, copy the **Application ID**. You need it for the invite link in step 2.
4. On the **Bot** page, click **Reset Token** and copy the token. This is your `DISCORD_TOKEN`.
   - Discord shows the token only once. If you lose it, reset it again. The old token then stops working.
   - Anyone who has the token can control the bot, so keep it private. Never commit it to git; the project's `.gitignore` already excludes `.env`.
5. On the same page, leave the three **Privileged Gateway Intents** turned off. The bot doesn't need them.

## 2. Invite the bot to your server

You need the **Manage Server** permission on the server.

Open this link, with your Application ID in place of `APPLICATION_ID`:

```
https://discord.com/oauth2/authorize?client_id=APPLICATION_ID&scope=bot&permissions=281475267251216
```

Choose your server, leave every permission ticked, and click **Authorize**. If you will have trigger channels in several servers, open the link once for each server.

The number at the end of the link grants exactly the permissions below. If you build the link yourself under **OAuth2 > URL Generator**, tick the `bot` scope and these permissions:

| Permission | What the bot uses it for |
|---|---|
| View Channels | Seeing the trigger channels, their categories and the channels it creates |
| Send Messages | Posting the setup prompt, the conversation panel and the offer of extra time in new channels, posting them again below new messages so they stay in view, and telling members in a trigger channel why they got no channel |
| Read Message History | Finding its own messages from before a restart, to replace them with live ones |
| Embed Links | Formatting those messages, with their countdowns, as embeds |
| Connect | Moving members into the new channels, and stopping banned speakers from joining (a bot can only deny a permission it has) |
| Manage Channels | Creating, renaming and deleting channels, and setting the status of channels the bot isn't connected to |
| Manage Roles | Copying the category's permission settings to each new channel, and banning speakers from a channel. Channel settings call this **Manage Permissions**. |
| Move Members | Moving the host into their new channel, and disconnecting banned speakers |
| Mute Members | Muting and unmuting speakers |
| Set Voice Channel Status | Showing the minutes passed and the topic under the channel's name |

Discord creates a role named after the bot that holds these permissions. Don't remove the permissions from that role. The bot doesn't need **Administrator**, so don't give it that.

## 3. Prepare the server

Members join a **trigger channel** to get their own voice channel. You can have one trigger channel or several: for example one per category, or one in each server the bot is in.

### Choose the categories

The bot creates each new channel in the category of the trigger channel its host joined, and gives it the same permissions as that category. Anyone who can see the category can therefore see the new channels. To offer channels with different permissions, such as a public area and a members-only area, put a trigger channel in each of those categories.

If a trigger channel is not in a category, the bot creates its new channels outside any category, with no permission settings of their own.

If a category has its own permission settings, make sure they don't deny the bot any permission in the table above. Discord also lets the bot copy a permission only if the bot holds that permission itself. If the category gives a role a permission the bot doesn't have, such as Priority Speaker, creating a channel fails and the member is told the bot is missing a permission. To fix it, give the bot's role that permission too, or remove it from the category.

### Create the trigger channels

In each of those categories, create a voice channel, for example "➕ Start a conversation". Members join it to get their own channel.

- Members need **View Channel** and **Connect** on each trigger channel.
- Leave the user limit off, because several members may join at once. Each member stays only until the bot moves them into their new channel.

### Copy the trigger channels' IDs

1. In Discord, open **User Settings > Advanced** and turn on **Developer Mode**.
2. Right-click each trigger channel and choose **Copy Channel ID**. Together, these IDs make up your `TRIGGER_CHANNEL_IDS`.

## 4. Fill in the .env file

The bot reads its settings from a file named `.env` in the folder it is started from. In the bot's folder, copy `.env.example` to `.env` and fill in the values:

| Setting | Required | What it is |
|---|---|---|
| `DISCORD_TOKEN` | Yes | The token from step 1. |
| `TRIGGER_CHANNEL_IDS` | Yes | The trigger channels' IDs from step 3, separated by commas. One ID is fine. |
| `DATABASE_PATH` | No | Where the bot keeps its SQLite database file. The default is `bot.db` in the folder the bot is started from. The bot creates the file, but the folder must already exist. |

For example:

```sh
DISCORD_TOKEN=your-bot-token
TRIGGER_CHANNEL_IDS=123456789012345678,234567890123456789
DATABASE_PATH=/opt/timedconv/bot.db
```

- Keep `.env` private, because it holds the token. On Linux, run `chmod 600 .env`.
- If a setting is also set as an environment variable, the environment variable wins over `.env`.
- Restart the bot after you change `.env`.

## 5. Check the settings

When the bot starts, it checks the settings and stops if one is wrong:

| Message | What to do |
|---|---|
| `DISCORD_TOKEN is not set. Add the bot's token to the .env file.` | Add the token. Check that the file is named `.env` and is in the folder you start the bot from. |
| `TRIGGER_CHANNEL_IDS must list the numeric IDs of the trigger voice channels, separated by commas.` | Paste the channel IDs only: digits, separated by commas, with no quotes. Check also that the setting is named `TRIGGER_CHANNEL_IDS`, with an S. |
| `Improper token has been passed.` | The token is wrong, or it was reset. Copy a new one from the **Bot** page. |

Once the bot is connected, it logs one of these for each trigger channel:

- `Watching trigger channel '<name>' in '<server>'`: that trigger channel is set up.
- `Trigger channel <ID> in TRIGGER_CHANNEL_IDS is not a voice channel the bot can see`: the ID is for a channel that is not a voice channel, or that is in a server the bot isn't in, or that the bot can't view. The other trigger channels still work.

## Fixed settings

These are set in code, in `bot/core/domain/temp_channel.py`, not in `.env`:

| Setting | Value | Constant |
|---|---|---|
| People allowed in each channel, the host included | 5 | `USER_LIMIT` |
| Time to start the conversation | 2 minutes | `SETUP_TIME_LIMIT` |
| Conversation lengths to choose from | 20, 30, 40 and 50 minutes | `DURATION_CHOICES` |
| Extra time the host can add, once | 5 minutes | `EXTENSION_TIME` |
| How long the extra time is offered | 1 minute | `EXTENSION_OFFER_TIME` |
| Icon in front of the channel's name | ⏱️ | `CONVERSATION_ICON` |
| The status: minutes passed in front of the topic | "⏳ 12/30 min · <topic>", "⏰ Time's up · <topic>" | `PROGRESS_STATUS`, `TIME_UP_STATUS` |
