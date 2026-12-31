import asyncio
from types import SimpleNamespace

import pytest

from database.db import Database
from database.repo import Repo
from handlers import download as download_handlers
from services.pending import PendingStore
from services.ytdlp import MediaInfo, PlaylistEntry


class FakeUser:
    id = 42
    is_bot = False
    username = "tester"
    first_name = "Тест"
    language_code = "ru"


class FakeMessage:
    def __init__(self, text=""):
        self.text = text
        self.from_user = FakeUser()
        self.chat = SimpleNamespace(id=42, type="private")
        self.sent = []
        self.edits = []
        self.replies = []
        self.markups = []
        self.deleted = False
        self.bot = None

    async def answer(self, text="", reply_markup=None, **kwargs):
        self.sent.append(text)
        self.markups.append(reply_markup)
        child = FakeMessage(text)
        child.bot = self.bot
        return child

    async def reply(self, text="", reply_markup=None, **kwargs):
        self.replies.append(text)
        reply = FakeMessage(text)
        reply.bot = self.bot
        return reply

    async def edit_text(self, text, reply_markup=None, **kwargs):
        self.edits.append(text)
        self.markups.append(reply_markup)

    async def edit_reply_markup(self, reply_markup=None):
        self.markups.append(reply_markup)

    async def delete(self):
        self.deleted = True

    async def answer_photo(self, photo, caption=None, reply_markup=None, **kwargs):
        return self


class FakeCallback:
    def __init__(self, data, message=None):
        self.data = data
        self.from_user = FakeUser()
        self.message = message or FakeMessage()
        self.answers = []

    async def answer(self, text=None, show_alert=False):
        self.answers.append((text, show_alert))


@pytest.fixture
async def env(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.connect()
    repo = Repo(db)
    await repo.ensure_defaults({"daily_limit": 10, "max_file_size_mb": 50})
    settings = SimpleNamespace(
        daily_limit=10,
        max_file_size_mb=50,
        admin_ids=frozenset(),
        owner_id=999,
        timezone="Europe/Moscow",
        meta_timeout_seconds=10,
        temp_dir=tmp_path / "temp",
        max_tasks_per_user=2,
    )
    (tmp_path / "temp").mkdir()
    yield repo, settings, tmp_path / "temp"
    await db.close()


async def test_cb_quality_back_uses_pending(env):
    repo, settings, temp_dir = env
    pending = PendingStore()
    info = MediaInfo(
        url="https://youtube.com/watch?v=abc",
        title="Тестовое видео",
        duration=125,
        thumbnail=None,
        uploader="Автор",
        platform="YouTube",
        qualities=("best", "720"),
    )
    item = pending.add(user_id=42, chat_id=42, url=info.url, info=info)
    cb = FakeCallback(f"q:{item.token}:back", message=FakeMessage())
    await download_handlers.cb_quality(
        callback=cb,
        pending=pending,
        repo=repo,
        settings=settings,
        downloader=None,
        lang="ru",
        admin=None,
    )
    assert cb.answers == [ (None, False) ] or cb.answers
    assert any(m is not None for m in cb.message.markups)


async def test_cb_audio_format_uses_pending(env):
    repo, settings, temp_dir = env
    pending = PendingStore()
    info = MediaInfo(
        url="https://youtube.com/watch?v=abc",
        title="Тестовое видео",
        duration=125,
        thumbnail=None,
        uploader="Автор",
        platform="YouTube",
    )
    item = pending.add(user_id=42, chat_id=42, url=info.url, info=info)

    class FakeDownloader:
        async def perform(self, req):
            return SimpleNamespace(status="sent")

    cb = FakeCallback(f"qa:{item.token}:mp3", message=FakeMessage())
    await download_handlers.cb_audio_format(
        callback=cb,
        pending=pending,
        repo=repo,
        settings=settings,
        downloader=FakeDownloader(),
        lang="ru",
        admin=None,
    )
    await asyncio.sleep(0.1)
    assert cb.answers and cb.answers[-1][0] is None


async def test_cb_playlist_uses_pending(env):
    repo, settings, temp_dir = env
    pending = PendingStore()
    info = MediaInfo(
        url="https://youtube.com/playlist?list=PL",
        title="Плейлист",
        duration=None,
        thumbnail=None,
        uploader="Автор",
        platform="YouTube",
        is_playlist=True,
        entries=(PlaylistEntry(url="https://youtu.be/1", title="V1"),),
        playlist_total=1,
    )
    item = pending.add(user_id=42, chat_id=42, url=info.url, info=info)

    class FakeDownloader:
        async def perform(self, req):
            return SimpleNamespace(status="sent")

    cb = FakeCallback(f"pl:{item.token}", message=FakeMessage())
    await download_handlers.cb_playlist(
        callback=cb,
        pending=pending,
        repo=repo,
        settings=settings,
        downloader=FakeDownloader(),
        lang="ru",
        admin=None,
    )
    await asyncio.sleep(0.2)
    assert cb.answers
