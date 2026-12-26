"""Сквозные сценарии обработчиков без Telegram: ссылка → карточка → кнопка → файл."""

import asyncio
from types import SimpleNamespace

import pytest

from database.db import Database
from database.repo import Repo
from downloader import Downloader
from handlers import download as download_handlers
from handlers import user as user_handlers
from services.pending import PendingStore
from services.ytdlp import MediaInfo
from utils import i18n

MB = 1024 * 1024
MP4_HEAD = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 32


class FakeYt:
    def __init__(self, thumbnail=None, info=None):
        self.downloads = []
        self.thumbnail = thumbnail
        self.info = info

    async def fetch_info(self, url):
        if self.info is not None:
            return self.info
        return MediaInfo(
            url=url,
            title="Тестовое видео",
            duration=125,
            thumbnail=self.thumbnail,
            uploader="Автор",
            platform="YouTube",
            qualities=("best", "720", "360"),
            has_video=True,
            size_hints={"best": 40 * MB, "720": 20 * MB, "360": 8 * MB, "m4a": 3 * MB},
        )

    async def estimate(self, url, spec):
        return None

    async def download(self, url, spec, dest_dir, progress):
        self.downloads.append((spec.kind, spec.quality))
        path = dest_dir / f"v-{spec.quality}.mp4"
        with path.open("wb") as fh:
            fh.write(MP4_HEAD)
            fh.truncate(5 * MB)
        return path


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
        self.videos = []
        self.audios = []
        self.documents = []
        self.markups = []
        self.deleted = False
        self.bot = None

    async def answer(self, text="", reply_markup=None, **kwargs):
        self.sent.append(text)
        self.markups.append(reply_markup)
        child = FakeMessage(text)
        child.bot = self.bot
        self.sent_messages = getattr(self, "sent_messages", [])
        self.sent_messages.append(child)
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
        self.photos = getattr(self, "photos", [])
        self.photos.append((caption, reply_markup))
        self.sent.append(caption or "")
        card = FakeMessage(caption or "")
        card.bot = self.bot
        card.markups.append(reply_markup)
        return card

    async def answer_media_group(self, media):
        self.albums = getattr(self, "albums", [])
        self.albums.append([item.caption for item in media])

    async def answer_video(self, video, caption=None, supports_streaming=None, **kwargs):
        self.videos.append(caption)

    async def answer_audio(self, audio, caption=None, **kwargs):
        self.audios.append(caption)

    async def answer_document(self, document, caption=None, **kwargs):
        self.documents.append(caption)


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
    await repo.ensure_defaults({"daily_limit": 10, "max_file_size_mb": 50, "daily_limit_": 0})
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


async def test_start_shows_spec_welcome_and_menu(env):
    repo, settings, _ = env
    message = FakeMessage("/start")
    bot = SimpleNamespace()
    await user_handlers.cmd_start(message, repo, settings, bot, "ru")
    assert message.sent[0] == i18n.DEFAULT_WELCOME_RU
    menu = message.markups[-1].inline_keyboard
    labels = [b.text for row in menu for b in row]
    for expected in ("🎬 Скачать видео", "🎵 Скачать аудио", "📥 Мои загрузки", "❓ Помощь", "ℹ️ О боте", "⚙️ Настройки"):
        assert expected in labels


async def test_custom_welcome_and_english(env):
    repo, settings, _ = env
    await repo.set_setting("welcome_text", "Своё приветствие")
    message = FakeMessage("/start")
    bot = SimpleNamespace()
    await user_handlers.cmd_start(message, repo, settings, bot, "ru")
    assert message.sent[0] == "Своё приветствие"
    message_en = FakeMessage("/start")
    await user_handlers.cmd_start(message_en, repo, settings, bot, "en")
    assert message_en.sent[0] == i18n.DEFAULT_WELCOME_EN


async def test_link_to_card_to_download(env, monkeypatch):
    repo, settings, temp_dir = env

    async def identity(url):
        return url

    monkeypatch.setattr(download_handlers, "ensure_safe_url", identity)

    fake_yt = FakeYt()
    pending = PendingStore()
    downloader = Downloader(
        yt=fake_yt, repo=repo, temp_dir=temp_dir, per_user_limit=2, global_limit=3, edit_interval=0.01
    )

    message = FakeMessage("вот ссылка https://youtube.com/watch?v=abc")
    message.reply = _reply_factory(message)
    await download_handlers.on_link(
        message=message,
        urls=["https://youtube.com/watch?v=abc"],
        repo=repo,
        settings=settings,
        yt=fake_yt,
        pending=pending,
        lang="ru",
        admin=None,
    )

    # карточка отправлена с качествами
    card = message.replies_objs[-1]
    assert "Тестовое видео" in card.edits[-1]
    assert "YouTube" in card.edits[-1]
    assert "Автор" in card.edits[-1]
    assert "2:05" in card.edits[-1]
    card_buttons = [b.callback_data for row in card.markups[-1].inline_keyboard for b in row]
    assert any(data.startswith("q:") and data.endswith(":720") for data in card_buttons)
    assert any(data.endswith(":360") for data in card_buttons)
    assert not any(data.endswith(":1080") for data in card_buttons)  # 1080 нет у видео
    assert any(data.endswith(":audio") for data in card_buttons)
    assert any(data.endswith(":auto") for data in card_buttons)

    token = next(data.split(":")[1] for data in card_buttons if data.startswith("q:"))
    callback = FakeCallback(f"q:{token}:720", message=card)
    await download_handlers.cb_quality(
        callback=callback,
        pending=pending,
        repo=repo,
        settings=settings,
        downloader=downloader,
        lang="ru",
        admin=None,
    )
    for _ in range(50):
        if fake_yt.downloads and not downloader.has_active(42):
            break
        await asyncio.sleep(0.02)

    assert fake_yt.downloads == [("video", "720")]
    records = await repo.user_downloads(42)
    assert records and records[0]["status"] == "done"
    assert records[0]["platform"] == "YouTube"
    assert records[0]["format"] == "mp4"


async def test_unavailable_quality_is_rejected(env, monkeypatch):
    repo, settings, temp_dir = env

    async def identity(url):
        return url

    monkeypatch.setattr(download_handlers, "ensure_safe_url", identity)
    fake_yt = FakeYt()
    pending = PendingStore()
    downloader = Downloader(yt=fake_yt, repo=repo, temp_dir=temp_dir, edit_interval=0.01)
    message = FakeMessage("https://youtube.com/watch?v=abc")
    message.reply = _reply_factory(message)
    await download_handlers.on_link(message, ["https://youtube.com/watch?v=abc"], repo, settings, fake_yt, pending, "ru", None)
    token = next(p.token for p in pending._items.values())
    callback = FakeCallback(f"q:{token}:1080")
    await download_handlers.cb_quality(callback, pending, repo, settings, downloader, "ru", None)
    assert callback.answers and "нет" in callback.answers[-1][0]
    assert fake_yt.downloads == []


async def test_ssrf_blocked_link_not_downloaded(env, monkeypatch):
    repo, settings, _ = env

    async def blocked(url):
        from utils.ssrf import UrlBlocked

        raise UrlBlocked("private")

    monkeypatch.setattr(download_handlers, "ensure_safe_url", blocked)
    fake_yt = FakeYt()
    message = FakeMessage("http://127.0.0.1/secret")
    await download_handlers.on_link(message, ["http://127.0.0.1/secret"], repo, settings, fake_yt, PendingStore(), "ru", None)
    assert message.replies and "внутренний адрес" in message.replies[0]
    assert fake_yt.downloads == []


async def test_repeat_download_from_history(env, monkeypatch):
    repo, settings, temp_dir = env

    async def identity(url):
        return url

    monkeypatch.setattr(download_handlers, "ensure_safe_url", identity)
    fake_yt = FakeYt()
    downloader = Downloader(
        yt=fake_yt, repo=repo, temp_dir=temp_dir, per_user_limit=2, global_limit=3, edit_interval=0.01
    )
    await repo.add_download(
        user_id=42, chat_id=42, url="https://youtube.com/watch?v=abc", title="Старое",
        kind="video", quality="720", platform="YouTube", format="mp4", status="done", file_size=10,
    )
    rows = await repo.user_downloads(42)
    download_id = rows[0]["id"]
    callback = FakeCallback(f"dlr:{download_id}")
    await download_handlers.cb_repeat(callback, repo, settings, fake_yt, downloader, "ru", None)
    for _ in range(100):
        if fake_yt.downloads and not downloader.has_active(42):
            break
        await asyncio.sleep(0.02)
    assert fake_yt.downloads == [("video", "720")]
    assert len(await repo.user_downloads(42)) == 2

    # убрать запись из истории
    delete_callback = FakeCallback(f"dld:{download_id}")
    await user_handlers.cb_download_remove(delete_callback, repo, settings, "ru")
    assert len(await repo.user_downloads(42)) == 1
    assert "Убрано" in delete_callback.answers[-1][0]


async def test_repeat_download_shows_error_when_link_unavailable(env, monkeypatch):
    from services.ytdlp import YtdlpError

    repo, settings, temp_dir = env

    async def identity(url):
        return url

    monkeypatch.setattr(download_handlers, "ensure_safe_url", identity)

    class GoneYt(FakeYt):
        async def fetch_info(self, url):
            raise YtdlpError("unavailable", "gone")

    downloader = Downloader(yt=GoneYt(), repo=repo, temp_dir=temp_dir)
    await repo.add_download(
        user_id=42, chat_id=42, url="https://youtube.com/watch?v=gone", title="Старое",
        kind="video", quality="720", status="done",
    )
    download_id = (await repo.user_downloads(42))[0]["id"]
    callback = FakeCallback(f"dlr:{download_id}")
    await download_handlers.cb_repeat(callback, repo, settings, GoneYt(), downloader, "ru", None)
    sent = callback.message.sent_messages[-1]
    assert "недоступно" in sent.edits[-1]


async def test_settings_language_switch(env):
    repo, _, _ = env
    await repo.upsert_user(42, "tester", "Тест", "ru")
    callback = FakeCallback("s:lang:en")
    await user_handlers.cb_settings_lang(callback, repo)
    prefs = await repo.get_prefs(42)
    assert prefs.language == "en"
    assert "Settings" in callback.message.edits[-1]


async def test_link_with_preview_sends_one_photo_card(env, monkeypatch):
    repo, settings, temp_dir = env

    async def identity(url):
        return url

    async def fake_preview(url):
        return b"\xff\xd8\xff\xe0" + b"\x00" * 32

    monkeypatch.setattr(download_handlers, "ensure_safe_url", identity)
    monkeypatch.setattr(download_handlers, "fetch_preview", fake_preview)
    fake_yt = FakeYt(thumbnail="https://cdn.example/t.jpg")
    pending = PendingStore()
    message = FakeMessage("https://youtube.com/watch?v=abc")
    message.reply = _reply_factory(message)

    await download_handlers.on_link(message, ["https://youtube.com/watch?v=abc"], repo, settings, fake_yt, pending, "ru", None)

    # превью пришло одним сообщением-карточкой с кнопками, отдельного фото нет
    assert len(message.photos) == 1
    caption, markup = message.photos[0]
    assert "Тестовое видео" in caption and "YouTube" in caption
    assert markup is not None
    buttons = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert any(data.startswith("q:") for data in buttons)
    placeholder = message.replies_objs[-1]
    assert placeholder.deleted is True
    assert placeholder.edits == []


async def test_link_without_preview_falls_back_to_text_card(env, monkeypatch):
    repo, settings, temp_dir = env

    async def identity(url):
        return url

    async def no_preview(url):
        return None

    monkeypatch.setattr(download_handlers, "ensure_safe_url", identity)
    monkeypatch.setattr(download_handlers, "fetch_preview", no_preview)
    fake_yt = FakeYt(thumbnail="https://cdn.example/t.jpg")
    message = FakeMessage("https://youtube.com/watch?v=abc")
    message.reply = _reply_factory(message)

    await download_handlers.on_link(message, ["https://youtube.com/watch?v=abc"], repo, settings, fake_yt, PendingStore(), "ru", None)

    assert getattr(message, "photos", []) == []
    card = message.replies_objs[-1]
    assert "Тестовое видео" in card.edits[-1]
    assert card.markups[-1] is not None
    assert card.deleted is False


async def test_gallery_card_and_download_all(env, monkeypatch):
    from services.ytdlp import MediaItem

    repo, settings, temp_dir = env
    temp_dir.mkdir(exist_ok=True)

    async def identity(url):
        return url

    monkeypatch.setattr(download_handlers, "ensure_safe_url", identity)

    async def no_preview(url):
        return None

    monkeypatch.setattr(download_handlers, "fetch_preview", no_preview)

    import downloader.core as core

    async def fake_media(url, *, kind, headers, dest_dir, stem, max_bytes):
        dest_dir.mkdir(parents=True, exist_ok=True)
        path = dest_dir / f"{stem}.jpg"
        path.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 32)
        return path

    monkeypatch.setattr(core, "download_media_item", fake_media)

    gallery = MediaInfo(
        url="https://www.instagram.com/p/abc/",
        title="Фото-пост",
        duration=None,
        thumbnail=None,
        uploader="Автор",
        platform="Instagram",
        has_video=False,
        items=tuple(MediaItem(f"https://cdn.example/{i}.jpg", "photo") for i in range(3)),
        is_gallery=True,
    )
    fake_yt = FakeYt(info=gallery)
    pending = PendingStore()
    downloader = Downloader(
        yt=fake_yt, repo=repo, temp_dir=temp_dir, per_user_limit=2, global_limit=3, edit_interval=0.01
    )
    message = FakeMessage("https://www.instagram.com/p/abc/")
    message.reply = _reply_factory(message)

    await download_handlers.on_link(message, ["https://www.instagram.com/p/abc/"], repo, settings, fake_yt, pending, "ru", None)

    card = message.replies_objs[-1]
    assert "Фото-пост" in card.edits[-1]
    assert "3 фото" in card.edits[-1]
    card_buttons = [b.callback_data for row in card.markups[-1].inline_keyboard for b in row]
    data = next(b for b in card_buttons if b.startswith("q:"))
    token = data.split(":")[1]
    labels = [b.text for row in card.markups[-1].inline_keyboard for b in row]
    assert any("Скачать всё (3)" in label for label in labels)

    callback = FakeCallback(f"q:{token}:best", message=card)
    await download_handlers.cb_quality(callback, pending, repo, settings, downloader, "ru", None)
    records = []
    for _ in range(100):
        records = await repo.user_downloads(42)
        if records and not downloader.has_active(42):
            break
        await asyncio.sleep(0.02)

    assert records and records[0]["status"] == "done" and records[0]["kind"] == "photo"


def _reply_factory(parent):
    async def _reply(text="", reply_markup=None, **kwargs):
        obj = FakeMessage(text)
        obj.bot = parent.bot
        parent.replies_objs = getattr(parent, "replies_objs", [])
        parent.replies_objs.append(obj)
        return obj

    return _reply
