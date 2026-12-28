import aiosqlite

from database.db import Database
from database.repo import Repo, UserPrefs


async def make_repo(tmp_path):
    db = Database(tmp_path / "test.db")
    await db.connect()
    return Repo(db), db


async def test_migration_from_old_schema_preserves_data(tmp_path):
    path = tmp_path / "old.db"
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(
            """
            CREATE TABLE users (
                user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
                language_code TEXT, created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL
            );
            CREATE TABLE downloads (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL, url TEXT NOT NULL, title TEXT, kind TEXT NOT NULL,
                quality TEXT, status TEXT NOT NULL, file_size INTEGER, error TEXT,
                created_at TEXT NOT NULL
            );
            INSERT INTO users VALUES (5, 'olduser', 'Старый', 'ru', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
            INSERT INTO downloads (user_id, chat_id, url, title, kind, quality, status, file_size, created_at)
            VALUES (5, 5, 'https://youtu.be/x', 'Старое видео', 'video', '720', 'done', 1000, '2026-01-01T00:00:00+00:00');
            """
        )
        await conn.commit()

    db = Database(path)
    await db.connect()
    repo = Repo(db)

    columns = {row["name"] for row in await db.fetchall("PRAGMA table_info(users)")}
    assert {"language", "pref_quality", "pref_format", "notifications"} <= columns
    dl_columns = {row["name"] for row in await db.fetchall("PRAGMA table_info(downloads)")}
    assert {"platform", "format"} <= dl_columns

    user = await repo.get_user(5)
    assert user is not None and user["username"] == "olduser"
    prefs = await repo.get_prefs(5)
    assert prefs == UserPrefs(language="ru", pref_quality="auto", pref_format="mp4", notifications=True)
    rows = await repo.user_downloads(5)
    assert rows and rows[0]["title"] == "Старое видео"


async def test_users_and_prefs(tmp_path):
    repo, db = await make_repo(tmp_path)
    try:
        assert await repo.upsert_user(1, "u1", "Имя", "ru") is True
        assert await repo.upsert_user(1, "u1new", "Имя", "ru") is False
        assert await repo.count_users() == 1
        await repo.set_user_field(1, "language", "en")
        await repo.set_user_field(1, "pref_quality", "720")
        await repo.set_user_field(1, "pref_format", "mp3")
        await repo.set_user_field(1, "notifications", False)
        prefs = await repo.get_prefs(1)
        assert prefs == UserPrefs(language="en", pref_quality="720", pref_format="mp3", notifications=False)
        try:
            await repo.set_user_field(1, "user_id", 2)
            raise AssertionError("должно падать")
        except ValueError:
            pass
        assert (await repo.find_user("1"))["user_id"] == 1
        assert (await repo.find_user("@u1new"))["user_id"] == 1
        assert (await repo.find_user("Имя"))["user_id"] == 1
        assert await repo.find_user("нет-такого") is None
    finally:
        await db.close()


async def test_settings_bool_and_int(tmp_path):
    repo, db = await make_repo(tmp_path)
    try:
        await repo.ensure_defaults({"daily_limit": 7, "maintenance": "0"})
        assert await repo.get_int_setting("daily_limit", 1) == 7
        assert await repo.get_bool_setting("maintenance", True) is False
        await repo.set_setting("maintenance", True)
        assert await repo.get_bool_setting("maintenance", False) is True
        await repo.set_setting("daily_limit", 3)
        assert await repo.get_int_setting("daily_limit", 0) == 3
        assert await repo.get_int_setting("missing", 42) == 42
    finally:
        await db.close()


async def test_bans_and_broadcast_recipients(tmp_path):
    repo, db = await make_repo(tmp_path)
    try:
        await repo.upsert_user(1)
        await repo.upsert_user(2)
        await repo.ban(2, "спам", 1)
        assert await repo.is_banned(2) and not await repo.is_banned(1)
        assert await repo.user_ids_for_broadcast() == [1]
        await repo.unban(2)
        assert not await repo.is_banned(2)
        assert await repo.user_ids_for_broadcast() == [1, 2]
    finally:
        await db.close()


async def test_downloads_stats(tmp_path):
    repo, db = await make_repo(tmp_path)
    try:
        await repo.upsert_user(1)
        await repo.add_download(user_id=1, chat_id=1, url="u1", title="A", kind="video", quality="720", platform="YouTube", format="mp4", status="done", file_size=10)
        await repo.add_download(user_id=1, chat_id=1, url="u2", title="B", kind="audio", quality="mp3", platform="YouTube", format="mp3", status="done", file_size=5)
        await repo.add_download(user_id=1, chat_id=1, url="u3", title="C", kind="video", quality="1080", platform="TikTok", format="mp4", status="failed")
        await repo.add_download(user_id=1, chat_id=1, url="u4", title="D", kind="video", quality="best", platform="TikTok", format="mp4", status="cancelled")
        assert await repo.count_downloads() == 4
        assert await repo.count_downloads("done") == 2
        assert await repo.count_downloads("failed") == 1
        assert await repo.count_user_downloads_since(1, "2000-01-01") == 2
        assert await repo.active_users_count("2000-01-01") == 1
        assert dict(await repo.top_platforms()) == {"YouTube": 2, "TikTok": 2}
        formats = dict(await repo.top_formats())
        assert formats["video mp4"] == 3 and formats["audio mp3"] == 1
        rows = await repo.user_downloads(1)
        assert rows and rows[0]["url"] == "u4" and rows[0]["id"]
        found = await repo.get_download(rows[0]["id"], 1)
        assert found is not None and found["url"] == "u4"
        assert await repo.get_download(rows[0]["id"], 2) is None
        await repo.delete_download(rows[0]["id"], 2)
        assert await repo.get_download(rows[0]["id"], 1) is not None
        await repo.delete_download(rows[0]["id"], 1)
        assert await repo.get_download(rows[0]["id"], 1) is None
    finally:
        await db.close()


async def test_admins_channels_events_broadcasts(tmp_path):
    repo, db = await make_repo(tmp_path)
    try:
        await repo.add_admin(2, "stats,logs", 1)
        assert (await repo.get_admin(2))["permissions"] == "stats,logs"
        assert len(await repo.list_admins()) == 1
        await repo.add_admin(2, "users", 1)
        assert (await repo.get_admin(2))["permissions"] == "users"
        await repo.remove_admin(2)
        assert await repo.get_admin(2) is None

        cid = await repo.add_channel("@chan", "Канал", 1)
        ch = await repo.get_channel(cid)
        assert ch and ch["chat_id"] == "@chan"
        await repo.add_channel("@chan", "Новое имя", 1)
        assert len(await repo.list_channels()) == 1
        assert (await repo.list_channels())[0]["title"] == "Новое имя"
        await repo.remove_channel(cid)
        assert await repo.list_channels() == []

        await repo.add_event(1, "test", "событие")
        await repo.add_error(1, "u", "ошибка")
        assert (await repo.list_events(5))[0]["message"] == "событие"
        assert (await repo.list_errors(5))[0]["message"] == "ошибка"

        bid = await repo.create_broadcast(1, "{}", total=10)
        await repo.update_broadcast(bid, status="done", sent=8, failed=2, finished_at="now")
        item = await repo.get_broadcast(bid)
        assert item["status"] == "done" and item["sent"] == 8 and item["failed"] == 2
        assert len(await repo.list_broadcasts(5)) == 1
    finally:
        await db.close()
