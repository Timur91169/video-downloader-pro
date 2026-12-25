from types import SimpleNamespace

import pytest
from aiogram.exceptions import TelegramAPIError

from database.db import Database
from database.repo import Repo
from services.subscription import (
    ChannelError,
    is_subscribed,
    missing_channels,
    normalize_channel,
    verify_channel,
)
from workers.cleanup import check_channels_once


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("@mychannel", "@mychannel"),
        ("mychannel", "@mychannel"),
        ("https://t.me/mychannel", "@mychannel"),
        ("t.me/mychannel/123", "@mychannel"),
        ("-1001234567890", "-1001234567890"),
    ],
)
def test_normalize_channel(raw, expected):
    assert normalize_channel(raw) == expected


@pytest.mark.parametrize("raw", ["", "a", "https://t.me/", "плохой канал!", "@ab"])
def test_normalize_channel_rejects_bad(raw):
    with pytest.raises(ChannelError):
        normalize_channel(raw)


class BotApiError(TelegramAPIError):
    def __init__(self):
        Exception.__init__(self, "Bad Request: chat not found")
        self.message = "Bad Request: chat not found"


class FakeBot:
    def __init__(self, status="administrator", member_status="member", chat_username=None):
        self.id = 999
        self.status = status
        self.member_status = member_status
        self.chat_username = chat_username

    async def get_chat(self, chat_id):
        if chat_id in ("@broken",):
            raise BotApiError
        return SimpleNamespace(id=-100123, username=self.chat_username, title="Мой канал")

    async def get_chat_member(self, chat_id, user_id):
        status = self.status if user_id == self.id else self.member_status
        return SimpleNamespace(status=status, is_member=status == "member")


async def test_verify_channel_ok_private():
    bot = FakeBot(status="administrator")
    stored, title = await verify_channel(bot, "@mychannel")
    assert stored == "-100123"
    assert title == "Мой канал"


async def test_verify_channel_ok_public():
    bot = FakeBot(status="creator", chat_username="mychannel")
    stored, title = await verify_channel(bot, "https://t.me/mychannel")
    assert stored == "@mychannel"


async def test_verify_channel_not_admin():
    bot = FakeBot(status="member")
    with pytest.raises(ChannelError) as info:
        await verify_channel(bot, "@mychannel")
    assert "администратор" in str(info.value)


async def test_verify_channel_not_found():
    bot = FakeBot()
    with pytest.raises(ChannelError):
        await verify_channel(bot, "@broken")


@pytest.mark.parametrize(
    ("status", "expected"),
    [("member", True), ("administrator", True), ("creator", True), ("left", False), ("kicked", False), ("restricted", False)],
)
async def test_is_subscribed(status, expected):
    bot = FakeBot(member_status=status)
    assert await is_subscribed(bot, 1, "@chan") is expected


async def test_missing_channels():
    bot = FakeBot(member_status="left")
    channels = [{"chat_id": "@a", "title": "A"}, {"chat_id": "@b", "title": "B"}]
    assert len(await missing_channels(bot, 1, channels)) == 2
    bot.member_status = "member"
    assert await missing_channels(bot, 1, channels) == []


async def test_check_channels_once_reports_problems(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.connect()
    repo = Repo(db)
    try:
        await repo.add_channel("-100555", "Пропавший канал", 1)
        bot = FakeBot(status="member")
        problems = await check_channels_once(bot, repo, None)
        assert len(problems) == 1 and "Пропавший канал" in problems[0]
    finally:
        await db.close()
