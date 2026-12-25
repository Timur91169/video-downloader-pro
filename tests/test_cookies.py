"""yt-dlp cookies, ротация client'ов YouTube и админ-раздел YouTube / cookies."""

from types import SimpleNamespace

import pytest

from admin import cookies as admin_cookies
from admin.guard import panel_keyboard
from config import BASE_DIR, load_settings
from database.db import Database
from database.repo import Repo
from services import ytdlp as ytdlp_module
from services.cookies import (
    CookiesFormatError,
    cookies_status,
    remove_cookies,
    save_cookies,
    validate_netscape_cookies,
)
from services.permissions import AdminContext
from services.ytdlp import YOUTUBE_CLIENTS, YtdlpError, YtdlpService, map_error
from utils import i18n

VALID_COOKIES = (
    "# Netscape HTTP Cookie File\n"
    "# This is a generated file! Do not edit.\n"
    "\n"
    ".youtube.com\tTRUE\t/\tTRUE\t1999999999\tVISITOR_INFO1_LIVE\tabc123\n"
    ".youtube.com\tTRUE\t/\tFALSE\t0\tPREF\tf6=400\n"
)


def _info():
    return {
        "title": "Тестовое видео",
        "extractor_key": "Youtube",
        "formats": [{"format_id": "18", "height": 360, "vcodec": "avc1", "acodec": "mp4a"}],
    }


class FakeYDL:
    """Подменяет yt_dlp.YoutubeDL: записывает опции и отдаёт заранее заданные результаты."""

    calls = []
    behavior = []  # список Exception или dict — по порядку вызовов

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=False):
        FakeYDL.calls.append((url, dict(self.opts), download))
        result = FakeYDL.behavior.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


@pytest.fixture
def fake_ydl(monkeypatch):
    FakeYDL.calls = []
    FakeYDL.behavior = []
    monkeypatch.setattr(ytdlp_module.yt_dlp, "YoutubeDL", FakeYDL)
    return FakeYDL


def _clients_of(calls):
    result = []
    for _url, opts, _dl in calls:
        args = opts.get("extractor_args")
        result.append(args["youtube"]["player_client"][0] if args else None)
    return result


# --- cookies в опциях ---


def test_cookies_file_passed_to_opts_when_exists(tmp_path, fake_ydl):
    cookies = tmp_path / "cookies.txt"
    service = YtdlpService(tmp_path / "temp", cookies_file=cookies)

    assert "cookiefile" not in service._base_opts()

    cookies.write_text(VALID_COOKIES, encoding="utf-8")
    assert service._base_opts()["cookiefile"] == str(cookies)

    # файл читается на каждый запрос: удалили — опция пропала
    cookies.unlink()
    assert "cookiefile" not in service._base_opts()


def test_cookies_file_is_used_in_extraction_opts(tmp_path, fake_ydl):
    cookies = tmp_path / "cookies.txt"
    cookies.write_text(VALID_COOKIES, encoding="utf-8")
    service = YtdlpService(tmp_path / "temp", cookies_file=cookies)
    fake_ydl.behavior = [_info()]

    service.fetch_info_sync("https://www.youtube.com/watch?v=abc")

    opts = fake_ydl.calls[0][1]
    assert opts["cookiefile"] == str(cookies)


def test_empty_cookies_file_is_ignored(tmp_path):
    cookies = tmp_path / "cookies.txt"
    cookies.write_text("", encoding="utf-8")
    service = YtdlpService(tmp_path / "temp", cookies_file=cookies)
    assert "cookiefile" not in service._base_opts()


# --- ротация player_client ---


def test_youtube_client_rotation_until_success(tmp_path, fake_ydl):
    service = YtdlpService(tmp_path / "temp")
    fake_ydl.behavior = [
        Exception("ERROR: [youtube] abc: Sign in to confirm you're not a bot"),
        Exception("ERROR: [youtube] abc: Sign in to confirm you're not a bot"),
        _info(),
    ]

    info = service.fetch_info_sync("https://youtu.be/abc")

    assert info.title == "Тестовое видео"
    assert _clients_of(fake_ydl.calls) == [None, "android", "ios"]
    for client in ("android", "ios", "web_safari", "tv"):
        assert client in YOUTUBE_CLIENTS


def test_youtube_all_clients_fail_with_sign_in_message(tmp_path, fake_ydl):
    service = YtdlpService(tmp_path / "temp")
    fake_ydl.behavior = [Exception("ERROR: [youtube] abc: Requested format is not available")]
    fake_ydl.behavior += [Exception("ERROR: [youtube] abc: Sign in to confirm you're not a bot")] * 4
    fake_ydl.behavior += [Exception("ERROR: [youtube] abc: Requested format is not available")]

    with pytest.raises(YtdlpError) as excinfo:
        service.fetch_info_sync("https://youtu.be/abc")

    assert excinfo.value.key == "youtube_login"
    assert _clients_of(fake_ydl.calls) == list(YOUTUBE_CLIENTS)


def test_non_youtube_does_not_rotate(tmp_path, fake_ydl):
    service = YtdlpService(tmp_path / "temp")
    fake_ydl.behavior = [Exception("ERROR: [vimeo] Sign in required")]

    with pytest.raises(YtdlpError):
        service.fetch_info_sync("https://vimeo.com/12345")

    assert len(fake_ydl.calls) == 1
    assert "extractor_args" not in fake_ydl.calls[0][1]


def test_private_video_stops_rotation(tmp_path, fake_ydl):
    service = YtdlpService(tmp_path / "temp")
    fake_ydl.behavior = [Exception("ERROR: Private video. Sign in if you've been granted access")]

    with pytest.raises(YtdlpError) as excinfo:
        service.fetch_info_sync("https://youtu.be/abc")

    assert excinfo.value.key == "private"
    assert len(fake_ydl.calls) == 1


# --- понятная ошибка ---


def test_map_error_youtube_login():
    raw = (
        "ERROR: [youtube] 00cFjdk6U4k: Sign in to confirm you’re not a bot. "
        "Use --cookies-from-browser or --cookies for the authentication."
    )
    assert map_error(Exception(raw)) == ("youtube_login", False)
    assert i18n.t("ru", "youtube_login") == (
        "YouTube просит вход с сервера. Владелец может добавить cookies в админке."
    )
    assert "cookies in the admin panel" in i18n.t("en", "youtube_login")


# --- проверка файла cookies ---


def test_validate_netscape_cookies_ok():
    assert validate_netscape_cookies(VALID_COOKIES.encode("utf-8")) == 2
    one_line = b"# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tvalue\n"
    assert validate_netscape_cookies(one_line) == 1


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"   \n\n",
        b'[{"name": "SID", "value": "x"}]',
        b"not a cookie file",
        b".youtube.com\tTRUE\t/\tTRUE\t0\tSID\n",  # 6 полей
        b".youtube.com\tYES\t/\tTRUE\t0\tSID\tvalue\n",  # плохой TRUE/FALSE
        b".youtube.com\tTRUE\t/\tTRUE\tsoon\tSID\tvalue\n",  # срок не число
        b".youtube.com\tTRUE\t/\tTRUE\t0\t\tvalue\n",  # пустое имя
        b"# Netscape HTTP Cookie File\n# only comments\n",
        b"x" * (1024 * 1024 + 1),
    ],
)
def test_validate_netscape_cookies_broken(data):
    with pytest.raises(CookiesFormatError):
        validate_netscape_cookies(data)


def test_save_remove_and_status(tmp_path):
    path = tmp_path / "nested" / "cookies.txt"
    assert cookies_status(path).exists is False
    save_cookies(path, VALID_COOKIES.encode("utf-8"))
    status = cookies_status(path)
    assert status.exists is True
    assert status.lines == 5
    assert status.modified_at is not None
    assert remove_cookies(path) is True
    assert remove_cookies(path) is False
    assert path.exists() is False


# --- админка ---


class FakeUser:
    def __init__(self, uid=10):
        self.id = uid
        self.is_bot = False
        self.username = "owner"
        self.first_name = "Owner"
        self.language_code = "ru"


class FakeMessage:
    def __init__(self, text=""):
        self.text = text
        self.from_user = FakeUser()
        self.chat = SimpleNamespace(id=10, type="private")
        self.document = None
        self.sent = []
        self.markups = []
        self.edits = []

    async def answer(self, text="", reply_markup=None, **kwargs):
        self.sent.append(text)
        self.markups.append(reply_markup)
        return FakeMessage(text)

    async def edit_text(self, text, reply_markup=None, **kwargs):
        self.edits.append(text)
        self.markups.append(reply_markup)


class FakeCallback:
    def __init__(self, data, uid=10):
        self.data = data
        self.from_user = FakeUser(uid)
        self.message = FakeMessage()
        self.answers = []

    async def answer(self, text=None, show_alert=False):
        self.answers.append((text, show_alert))


class FakeState:
    def __init__(self):
        self.state = None
        self.cleared = False

    async def set_state(self, state):
        self.state = state

    async def clear(self):
        self.state = None
        self.cleared = True


class FakeBot:
    def __init__(self, data=b""):
        self.data = data

    async def download(self, file, destination):
        destination.write(self.data)
        return destination


@pytest.fixture
async def env(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.connect()
    repo = Repo(db)
    settings = SimpleNamespace(
        owner_id=10,
        admin_ids=frozenset(),
        timezone="Europe/Moscow",
        ytdlp_cookies_file=tmp_path / "cookies.txt",
    )
    yield repo, settings
    await db.close()


async def test_admin_upload_valid_cookies(env):
    repo, settings = env
    owner = AdminContext(10, True, frozenset())
    state = FakeState()
    message = FakeMessage()
    message.document = SimpleNamespace(file_name="cookies.txt", file_size=len(VALID_COOKIES))
    bot = FakeBot(VALID_COOKIES.encode("utf-8"))

    await admin_cookies.on_cookies_upload(message, owner, state, repo, settings, bot)

    assert state.cleared
    assert settings.ytdlp_cookies_file.read_bytes() == VALID_COOKIES.encode("utf-8")
    assert any("Cookies сохранены (2 шт.)" in text for text in message.sent)
    assert any("файл есть" in text for text in message.sent)
    assert any("Строк: 5" in text for text in message.sent)
    events = await repo.list_events(5)
    assert any(ev["kind"] == "cookies" and "2 шт." in ev["message"] for ev in events)


async def test_admin_upload_broken_cookies_does_not_overwrite(env):
    repo, settings = env
    owner = AdminContext(10, True, frozenset())
    settings.ytdlp_cookies_file.write_text(VALID_COOKIES, encoding="utf-8")
    state = FakeState()
    state.state = admin_cookies.CookiesStates.upload
    message = FakeMessage()
    message.document = SimpleNamespace(file_name="cookies.txt", file_size=20)
    bot = FakeBot(b'[{"name": "SID"}]')

    await admin_cookies.on_cookies_upload(message, owner, state, repo, settings, bot)

    assert settings.ytdlp_cookies_file.read_text(encoding="utf-8") == VALID_COOKIES
    assert any("Файл не подходит" in text for text in message.sent)
    assert not state.cleared and state.state is admin_cookies.CookiesStates.upload


async def test_admin_upload_requires_txt_document(env):
    repo, settings = env
    owner = AdminContext(10, True, frozenset())
    state = FakeState()
    state.state = admin_cookies.CookiesStates.upload

    no_doc = FakeMessage("просто текст")
    await admin_cookies.on_cookies_upload(no_doc, owner, state, repo, settings, FakeBot())
    assert any("Нужен именно документ" in text for text in no_doc.sent)
    assert not state.cleared

    bad_ext = FakeMessage()
    bad_ext.document = SimpleNamespace(file_name="cookies.json", file_size=10)
    await admin_cookies.on_cookies_upload(bad_ext, owner, state, repo, settings, FakeBot())
    assert any(".txt" in text for text in bad_ext.sent)
    assert not state.cleared


async def test_admin_cookies_only_owner(env):
    repo, settings = env
    admin = AdminContext(20, False, frozenset({"settings", "stats"}))
    # кнопки раздела нет у обычного админа
    labels = [b.text for row in panel_keyboard(admin).inline_keyboard for b in row]
    assert not any("YouTube / cookies" in label for label in labels)
    owner = AdminContext(10, True, frozenset())
    owner_labels = [b.text for row in panel_keyboard(owner).inline_keyboard for b in row]
    assert "📺 YouTube / cookies" in owner_labels

    for cb in (
        FakeCallback("adm:cookies", uid=20),
        FakeCallback("adm:cookies:upload", uid=20),
        FakeCallback("adm:cookies:del", uid=20),
    ):
        state = FakeState()
        if cb.data == "adm:cookies:del":
            await admin_cookies.cb_cookies_del(cb, admin, repo, settings)
        elif cb.data == "adm:cookies:upload":
            await admin_cookies.cb_cookies_upload(cb, admin, state)
        else:
            await admin_cookies.cb_cookies(cb, admin, settings)
        assert "только владельцу" in cb.answers[-1][0]
        assert state.state is None
        assert cb.message.edits == []

    # чужие документы в состоянии загрузки тоже отклоняются
    settings.ytdlp_cookies_file.write_text(VALID_COOKIES, encoding="utf-8")
    state = FakeState()
    state.state = admin_cookies.CookiesStates.upload
    message = FakeMessage()
    message.document = SimpleNamespace(file_name="cookies.txt", file_size=10)
    await admin_cookies.on_cookies_upload(
        message, admin, state, repo, settings, FakeBot(b"garbage")
    )
    assert state.cleared
    assert message.sent == []
    assert settings.ytdlp_cookies_file.read_text(encoding="utf-8") == VALID_COOKIES


async def test_admin_view_upload_prompt_delete(env):
    repo, settings = env
    owner = AdminContext(10, True, frozenset())

    cb = FakeCallback("adm:cookies")
    await admin_cookies.cb_cookies(cb, owner, settings)
    assert "файла нет" in cb.message.edits[-1]
    assert ("📤 Загрузить cookies.txt", "adm:cookies:upload") in [
        (b.text, b.callback_data) for row in cb.message.markups[-1].inline_keyboard for b in row
    ]

    up = FakeCallback("adm:cookies:upload")
    state = FakeState()
    await admin_cookies.cb_cookies_upload(up, owner, state)
    assert state.state is admin_cookies.CookiesStates.upload

    save_cookies(settings.ytdlp_cookies_file, VALID_COOKIES.encode("utf-8"))
    cb = FakeCallback("adm:cookies")
    await admin_cookies.cb_cookies(cb, owner, settings)
    data = [(b.text, b.callback_data) for row in cb.message.markups[-1].inline_keyboard for b in row]
    assert ("🗑 Удалить cookies", "adm:cookies:del") in data
    assert "файл есть" in cb.message.edits[-1]

    delete = FakeCallback("adm:cookies:del")
    await admin_cookies.cb_cookies_del(delete, owner, repo, settings)
    assert delete.answers[-1][0] == "Cookies удалены"
    assert settings.ytdlp_cookies_file.exists() is False
    assert "файла нет" in delete.message.edits[-1]


# --- .env ---


def test_config_cookies_path(tmp_path, monkeypatch):
    monkeypatch.delenv("YTDLP_COOKIES_FILE", raising=False)
    monkeypatch.delenv("OWNER_ID", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("BOT_TOKEN=123:abc\nOWNER_ID=10\n", encoding="utf-8")
    settings = load_settings(env_file)
    assert settings.ytdlp_cookies_file == BASE_DIR / "cookies.txt"

    monkeypatch.setenv("YTDLP_COOKIES_FILE", "data/my_cookies.txt")
    settings = load_settings(env_file)
    assert settings.ytdlp_cookies_file == BASE_DIR / "data" / "my_cookies.txt"
