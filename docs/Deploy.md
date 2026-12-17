# Deploy on Ubuntu 20.04.6 LTS

This guide runs the bot on an Ubuntu 20.04.6 LTS server as a systemd service. The service starts the bot when the server boots, and restarts it if it crashes.

## Before you start

You need:

- The bot set up in Discord, with its token and the trigger channels' IDs. See [Configure](Configure.md), steps 1 to 3.
- An Ubuntu 20.04.6 LTS server that you can reach over SSH with a user that can run `sudo`.
- Outgoing internet access on the server. The bot connects out to Discord, so you don't need to open any incoming ports.

Ubuntu 20.04 comes with Python 3.8, but the bot needs Python 3.14. You will install Python 3.14 with uv, only for the bot's user. Don't install Python with `apt`, and don't change the system's Python.

Run only one copy of the bot with the same token. If the bot is running on your computer, stop it before you start it on the server.

## 1. Install the tools

Install curl and git:

```sh
sudo apt update
sudo apt install -y curl git
```

Install uv into `/usr/local/bin`, so that every user can run it:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
uv --version
```

## 2. Create a user for the bot

```sh
sudo adduser --system --group --home /opt/timedconv timedconv
```

The bot runs as the `timedconv` user, which can't log in. The user's home folder, `/opt/timedconv`, will hold the code, Python and the database.

## 3. Get the code

Open a shell as the bot's user. Run the rest of the commands in steps 3 to 6 in this shell:

```sh
sudo -u timedconv -H bash
cd ~
```

If the code is in a git repository that the server can reach, clone it:

```sh
git clone <repository-url> app
```

Otherwise, copy it from your computer:

1. On your computer, in the project folder, pack the code into an archive. Leave out your `.venv`, `.env` and database:

   ```sh
   tar --exclude=.git --exclude=.venv --exclude=.env --exclude="*.db" --exclude=__pycache__ --exclude=.pytest_cache -czf ../timedconv.tar.gz .
   scp ../timedconv.tar.gz <you>@<server>:/tmp/
   ```

   These commands work in PowerShell on Windows 10 and later, as well as on macOS and Linux.

2. On the server, in the bot user's shell, unpack the archive:

   ```sh
   mkdir app
   tar -xzf /tmp/timedconv.tar.gz -C app
   ```

## 4. Install Python and the libraries

```sh
cd ~/app
uv python install
uv sync --frozen --no-dev
```

- `uv python install` reads `.python-version` and installs Python 3.14 under `/opt/timedconv`. It warns that `/opt/timedconv/.local/bin` is not on your PATH. You can ignore the warning, because the bot runs the Python in `.venv` directly.
- `uv sync` creates `.venv` and installs the exact library versions from `uv.lock`, without the test tools.

## 5. Create the .env file

```sh
cp .env.example .env
chmod 600 .env
nano .env
```

Fill in `DISCORD_TOKEN` and `TRIGGER_CHANNEL_IDS`, as described in [Configure](Configure.md#4-fill-in-the-env-file).

Also set `DATABASE_PATH=/opt/timedconv/bot.db`. This keeps the database outside the `app` folder, so it is safe when you replace the code.

## 6. Try the bot

```sh
.venv/bin/python main.py
```

When the bot logs `Watching trigger channel '<name>' in '<server>'` for each trigger channel, join one of them in Discord. The bot should create a voice channel called "<your name>'s Channel", move you into it, and post a 2-minute countdown in its text chat.

Press **Ctrl+C** to stop the bot, then type `exit` to leave the bot user's shell.

## 7. Run the bot as a service

Run this step as your own user, not in the bot user's shell: the bot's user can't use `sudo`. If you haven't left that shell yet, type `exit`. `whoami` should print your own username, not `timedconv`.

Create the service file:

```sh
sudo tee /etc/systemd/system/timedconv.service > /dev/null <<'EOF'
[Unit]
Description=Timed conversation Discord bot
Wants=network-online.target
After=network-online.target

[Service]
User=timedconv
Group=timedconv
WorkingDirectory=/opt/timedconv/app
ExecStart=/opt/timedconv/app/.venv/bin/python main.py
Restart=on-failure
RestartSec=10
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=full
ProtectHome=yes

[Install]
WantedBy=multi-user.target
EOF
```

Start the service, and set it to start at boot:

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now timedconv
systemctl status timedconv
```

The status should say `active (running)`.

## Everyday tasks

### Read the logs

```sh
journalctl -u timedconv -f          # follow new lines; Ctrl+C to stop
journalctl -u timedconv -b          # everything since the server booted
```

### Restart or stop the bot

Restart the bot after you change `.env`:

```sh
sudo systemctl restart timedconv
sudo systemctl stop timedconv
```

While the bot is stopped, nobody can get a channel, and no channel is deleted. The deadlines are kept in the database, so when the bot starts again it carries on: channels that emptied are deleted, a channel whose 2 minutes ran out is deleted, and a conversation whose time ran out is offered its 5 minutes. The bot also replaces its messages in each channel's chat with new ones, whose countdowns move again.

### Update the bot

The bot adds any new database tables and columns by itself when it starts, so an update needs no database step. If the new release needs another permission (the [list](Configure.md#2-invite-the-bot-to-your-server) says what each one is for), give it to the bot's role in **Server Settings > Roles**, or open the invite link again. Mute, Unmute and Ban need **Mute Members**, and replacing old messages after a restart needs **Read Message History**, which earlier releases didn't. Open a shell as the bot's user, and get the new code:

```sh
sudo -u timedconv -H bash
cd ~/app
git pull
```

If you copied the code instead, unpack the new archive over the old files with `tar -xzf /tmp/timedconv.tar.gz -C ~/app`.

Then, still in the bot user's shell, install any new libraries, leave the shell and restart the service:

```sh
uv sync --frozen --no-dev
exit
sudo systemctl restart timedconv
```

### Back up the database

`sqlite3` can copy the database safely while the bot is running:

```sh
sudo apt install -y sqlite3
sudo -u timedconv sqlite3 /opt/timedconv/bot.db ".backup '/opt/timedconv/bot-backup.db'"
```

Copy `bot-backup.db` somewhere off the server.

## Troubleshooting

| Problem | Cause and fix |
|---|---|
| `systemctl status` shows the service restarting again and again | The bot stops at start-up when a setting is wrong. Find the reason with `journalctl -u timedconv -n 50`, then see [Check the settings](Configure.md#5-check-the-settings). |
| `systemctl status` shows `status=200/CHDIR` | The service can't enter its `WorkingDirectory`. The code must be in `/opt/timedconv/app`, as in step 3: the service file's `ProtectHome=yes` hides `/home` from the service. |
| `systemctl status` shows `status=203/EXEC` | The service can't run `.venv/bin/python`. Usually `uv python install` and `uv sync` were run as another user. Delete `.venv` and repeat step 4 in the bot user's shell. |
| The log says `is not a voice channel the bot can see` | One of the IDs in `TRIGGER_CHANNEL_IDS` is wrong, or the bot can't view that channel. |
| No channel is created when you join a trigger channel | The log shows `Could not create a channel` and the reason. The bot also tells the member in the trigger channel's text chat, if it can post there. |
| The new channel has no countdown, and is deleted after 2 minutes | The bot can't post in the new channel's text chat. Give it Send Messages and Embed Links in the category. The log shows `Could not post the setup prompt`. |
| The minutes passed and topic don't appear under the channel's name | The bot is missing **Set Voice Channel Status** (or Manage Channels) in the category. The log shows `Could not set the status of channel`. |
| Mute says `I'm missing a permission I need for that` | The bot is missing **Mute Members**, which releases before Mute, Unmute and Ban didn't need. Give it to the bot's role in **Server Settings > Roles**, or open the invite link in [Configure](Configure.md#2-invite-the-bot-to-your-server) again. |
| Ban says `I'm missing a permission I need for that` | The bot is missing **Manage Roles** (Manage Permissions), **Connect** or **Move Members** in the category. |
| A member is still server muted after leaving a channel where they were muted | They disconnected from voice before the bot could unmute them: Discord can only unmute members who are connected. The bot unmutes them as soon as they join any voice channel in the server. If it doesn't, the log shows `Could not update a server mute`; a moderator can also unmute them by hand. |
| After a restart, the chat shows the bot's old messages, with stopped countdowns, as well as new ones | The bot is missing **Read Message History** in the category, so it can't find its old messages. The log shows `missing Read Message History`. The old messages scroll away; the new ones work. |
| The bot's messages don't move below new messages | The log shows `Could not move a message to the bottom`. If the reason is a rate limit, members are posting faster than Discord lets the bot follow; the messages catch up when the chat slows down. |
| A banned member can join again | They have the **Administrator** permission, which ignores channel permissions. |
| Members are told `Discord isn't letting me create any more channels in this server` | Discord limits how many channels a bot can create in a server in about a day. Wait until the time the message gives. If it happens after only a few channels, the bot is missing its workaround for a discord.py bug (`bot/adapters/driving/discord/rate_limits.py`). |
| Two channels are created for one member | Another copy of the bot is running with the same token, perhaps on your computer. Stop it. |
| `uv: command not found` | uv isn't in `/usr/local/bin`. Repeat step 1. |
