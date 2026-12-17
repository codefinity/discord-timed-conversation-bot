-- Database schema for the timed conversation bot (SQLite).
--
-- Running this script again is harmless: every statement uses IF NOT EXISTS,
-- so the bot runs it each time it starts.
--
-- Discord IDs (snowflakes) are stored as BIGINT. They fit in a signed 64-bit
-- integer, which is what both SQLite and Postgres use for BIGINT.
--
-- The statements are written so that Postgres also accepts them, to make a
-- Postgres repository easier to add.

-- One row for each voice channel the bot created. The row is kept after the
-- channel is deleted, as a record of when it ran: ended_at is NULL while the
-- channel is open, and is set when the channel is deleted. Queries for current
-- channels must therefore filter on ended_at IS NULL.
--
-- Discord owns each channel's current state (name, status, members), so none of
-- it is copied here; see docs/Architecture.md. This table holds only what
-- Discord does not know: the host, and where the channel's conversation is.
--
-- A column added here must also be added to an existing database, which
-- CREATE TABLE IF NOT EXISTS leaves alone: see _ADDED_COLUMNS in
-- channel_repository.py. A new table needs nothing more: it is created in an
-- existing database too.
CREATE TABLE IF NOT EXISTS temp_channels (
    -- NOT NULL is required: SQLite otherwise accepts NULL in a primary key
    -- that is not declared exactly as INTEGER PRIMARY KEY.
    channel_id        BIGINT    NOT NULL PRIMARY KEY,        -- Discord voice channel ID
    guild_id          BIGINT    NOT NULL,                    -- Discord server ID
    host_id           BIGINT    NOT NULL,                    -- member who created the channel
    -- The name the channel was created with, such as "Nikhil's Channel". It is
    -- not updated when the host names the channel.
    name              TEXT      NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
    -- Where the channel is in its life (Phase in bot/core/domain/temp_channel.py).
    phase             TEXT      NOT NULL
        CHECK (phase IN ('setup', 'running', 'time_up', 'extended', 'closing')),
    -- When the current phase ends. The repository writes it as ISO 8601 text
    -- with its UTC offset, such as '2026-12-17 18:30:00.000000+00:00'.
    deadline          TIMESTAMP WITH TIME ZONE NOT NULL,
    -- The conversation length the host chose, in minutes; NULL until they start it.
    duration_minutes  INTEGER   CHECK (duration_minutes IS NULL OR duration_minutes > 0),
    -- The topic the host chose; NULL until they start the conversation. The
    -- channel's status shows it after the minutes that have passed, which
    -- change every minute, and Discord does not let the bot read the status back.
    topic             TEXT,
    started_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,  -- UTC, when the channel was created
    -- UTC, when the channel was deleted; NULL while it is open.
    -- Set it with CURRENT_TIMESTAMP in the UPDATE so it has the same format as
    -- started_at: SQLite stores both as text and compares them as text.
    ended_at          TIMESTAMP,
    CHECK (ended_at IS NULL OR ended_at >= started_at)
);

-- A member hosts only one channel at a time (docs/Features.md). The bot checks
-- this before it creates a channel; the index enforces it as well, and lets the
-- bot quickly find the open channel a member hosts. It covers only open
-- channels, so it stays small however many ended channels pile up.
CREATE UNIQUE INDEX IF NOT EXISTS ix_temp_channels_open_host_id
    ON temp_channels (host_id)
    WHERE ended_at IS NULL;

-- The members each host has muted in their channel (features 7 to 9). A row is
-- deleted when the host unmutes or bans the member, and with the rest of the
-- channel's rows when the channel ends.
CREATE TABLE IF NOT EXISTS muted_speakers (
    channel_id  BIGINT NOT NULL REFERENCES temp_channels (channel_id),
    member_id   BIGINT NOT NULL,
    PRIMARY KEY (channel_id, member_id)
);

-- The members the bot has server muted, and must unmute. Discord's server mute
-- is the only one that takes effect at once, but it applies across the whole
-- server and stays when the member leaves the channel. Discord can only lift
-- it while the member is connected to voice, which may be long after the
-- channel has ended, so it is kept per server and member, not per channel.
-- The bot leaves alone server mutes not recorded here, such as a moderator's.
CREATE TABLE IF NOT EXISTS server_mutes (
    guild_id   BIGINT NOT NULL,
    member_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, member_id)
);
