"""Reading the trigger channel IDs from .env, and the invite link in docs/Configure.md."""

import re
from pathlib import Path

import discord
import pytest

from main import parse_channel_ids


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("123", {123}),
        ("123,456", {123, 456}),
        (" 123 , 456 ", {123, 456}),
        ("123,456,", {123, 456}),  # a trailing comma is fine
        ("123,123", {123}),
    ],
)
def test_parses_channel_ids(raw, expected):
    assert parse_channel_ids(raw) == frozenset(expected)


@pytest.mark.parametrize("raw", ["", "  ", ",", "abc", "123,abc", "123;456", "-5", "12.5", '"123"'])
def test_refuses_anything_but_channel_ids(raw):
    with pytest.raises(ValueError):
        parse_channel_ids(raw)


# The permissions the bot needs, as listed in docs/Configure.md.
REQUIRED_PERMISSIONS = discord.Permissions(
    view_channel=True,
    send_messages=True,
    read_message_history=True,
    embed_links=True,
    connect=True,
    manage_channels=True,
    manage_roles=True,
    move_members=True,
    mute_members=True,
    set_voice_channel_status=True,
)


def test_the_invite_link_grants_exactly_the_permissions_the_bot_needs():
    configure = Path(__file__).parent.parent / "docs" / "Configure.md"
    [permissions] = set(re.findall(r"permissions=(\d+)", configure.read_text(encoding="utf-8")))
    assert int(permissions) == REQUIRED_PERMISSIONS.value
