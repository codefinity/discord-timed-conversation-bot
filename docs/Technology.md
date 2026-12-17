# Technology

## Language
Python 3.14 (pinned in `.python-version`)

## Package and environment manager
uv

## Libraries
- discord.py: receives events from Discord and makes changes in Discord. Version 2.6 or later is needed for the popup's drop-down list (`discord.ui.Label` with a `discord.ui.Select`).
- aiosqlite: async access to SQLite
- python-dotenv: loads the settings from the `.env` file

## Testing
pytest. The tests use fake driven ports (`tests/fakes.py`), including a fake clock, so they don't connect to Discord or wait for real time to pass. The SQLite repository is tested against a real database file.

## UI
Discord embeds, buttons and popups (modals)

## Database
SQLite. It can be replaced with Postgres later by adding a new driven adapter, without changing the core (see Architecture.md).

## Configuration
A `.env` file holding the bot token and the IDs of the trigger voice channels, and optionally the path of the database file. `.env.example` lists the settings.

## Deployment
Ubuntu 20.04.6 LTS server. Its system Python is 3.8, so Python 3.14 is installed through uv (`uv python install`), not apt.
