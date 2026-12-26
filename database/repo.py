from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from database.db import Database
from services.limits import utc_now_iso


@dataclass(frozen=True)
class UserPrefs:
    language: str = "ru"
    pref_quality: str = "auto"
    pref_format: str = "mp4"
    notifications: bool = True


class Repo:
    """Все запросы к базе в одном месте."""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def _scalar(self, sql: str, params: tuple[Any, ...] = (), default: int = 0) -> int:
        row = await self.db.fetchone(sql, params)
        if row is None or row[0] is None:
            return default
        return int(row[0])

    # --- настройки (key/value) ---

    async def ensure_defaults(self, defaults: dict[str, str | int]) -> None:
        for key, value in defaults.items():
            await self.db.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, str(value)),
            )

    async def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = await self.db.fetchone("SELECT value FROM settings WHERE key = ?", (key,))
        if row is None:
            return default
        return str(row["value"])

    async def get_int_setting(self, key: str, default: int) -> int:
        raw = await self.get_setting(key)
        if raw is None:
            return default
        try:
            return int(raw)
        except ValueError:
            return default

    async def get_bool_setting(self, key: str, default: bool) -> bool:
        raw = await self.get_setting(key)
        if raw is None:
            return default
        return raw.strip().lower() in {"1", "true", "yes", "on"}

    async def set_setting(self, key: str, value: str | int | bool) -> None:
        if isinstance(value, bool):
            value = "1" if value else "0"
        await self.db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )

    # --- пользователи ---

    async def upsert_user(
        self,
        user_id: int,
        username: str | None = None,
        first_name: str | None = None,
        language_code: str | None = None,
    ) -> bool:
        """Создаёт или обновляет пользователя. Возвращает True для нового пользователя."""
        exists = await self.db.fetchone("SELECT 1 FROM users WHERE user_id = ?", (user_id,))
        now = utc_now_iso()
        await self.db.execute(
            """
            INSERT INTO users (user_id, username, first_name, language_code, created_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name,
                language_code = excluded.language_code,
                last_seen_at = excluded.last_seen_at
            """,
            (user_id, username, first_name, language_code, now, now),
        )
        return exists is None

    async def touch_user(self, user_id: int) -> None:
        await self.db.execute("UPDATE users SET last_seen_at = ? WHERE user_id = ?", (utc_now_iso(), user_id))

    async def get_user(self, user_id: int) -> dict[str, Any] | None:
        row = await self.db.fetchone(
            """
            SELECT u.user_id, u.username, u.first_name, u.created_at, u.last_seen_at,
                   u.language, u.pref_quality, u.pref_format, u.notifications,
                   (SELECT COUNT(*) FROM downloads d
                     WHERE d.user_id = u.user_id AND d.status = 'done') AS done_count,
                   EXISTS(SELECT 1 FROM bans b WHERE b.user_id = u.user_id) AS is_banned
            FROM users u WHERE u.user_id = ?
            """,
            (user_id,),
        )
        return dict(row) if row else None

    async def get_prefs(self, user_id: int) -> UserPrefs:
        user = await self.get_user(user_id)
        if not user:
            return UserPrefs()
        return UserPrefs(
            language="en" if user.get("language") == "en" else "ru",
            pref_quality=str(user.get("pref_quality") or "auto"),
            pref_format=str(user.get("pref_format") or "mp4"),
            notifications=bool(user.get("notifications", 1)),
        )

    async def set_user_field(self, user_id: int, field: str, value: Any) -> None:
        allowed = {"language", "pref_quality", "pref_format", "notifications"}
        if field not in allowed:
            raise ValueError(f"Нельзя менять поле {field}")
        if isinstance(value, bool):
            value = 1 if value else 0
        await self.db.execute(f"UPDATE users SET {field} = ? WHERE user_id = ?", (value, user_id))

    async def list_users(self, limit: int = 10, offset: int = 0) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            """
            SELECT u.user_id, u.username, u.first_name, u.created_at, u.last_seen_at,
                   (SELECT COUNT(*) FROM downloads d
                     WHERE d.user_id = u.user_id AND d.status = 'done') AS done_count,
                   EXISTS(SELECT 1 FROM bans b WHERE b.user_id = u.user_id) AS is_banned
            FROM users u
            ORDER BY u.last_seen_at DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        )
        return [dict(row) for row in rows]

    async def find_user(self, query: str) -> dict[str, Any] | None:
        query = query.strip()
        if not query:
            return None
        if query.lstrip("-").isdigit():
            return await self.get_user(int(query))
        row = await self.db.fetchone(
            """
            SELECT user_id FROM users
            WHERE lower(username) = lower(?) OR lower(first_name) = lower(?)
            ORDER BY last_seen_at DESC LIMIT 1
            """,
            (query.lstrip("@"), query),
        )
        if row is None:
            return None
        return await self.get_user(int(row["user_id"]))

    async def count_users(self) -> int:
        return await self._scalar("SELECT COUNT(*) FROM users")

    async def count_users_since(self, since_iso: str) -> int:
        return await self._scalar("SELECT COUNT(*) FROM users WHERE created_at >= ?", (since_iso,))

    async def count_active_users_since(self, since_iso: str) -> int:
        return await self._scalar(
            "SELECT COUNT(*) FROM downloads WHERE created_at >= ?", (since_iso,)
        )

    async def active_users_count(self, since_iso: str) -> int:
        return await self._scalar(
            "SELECT COUNT(DISTINCT user_id) FROM downloads WHERE created_at >= ?", (since_iso,)
        )

    async def user_ids_for_broadcast(self) -> list[int]:
        rows = await self.db.fetchall(
            """
            SELECT u.user_id FROM users u
            LEFT JOIN bans b ON b.user_id = u.user_id
            WHERE b.user_id IS NULL
            ORDER BY u.user_id
            """
        )
        return [int(row["user_id"]) for row in rows]

    async def user_id_for_broadcast(self) -> list[int]:
        """Алиас для user_ids_for_broadcast (совместимость со старым кодом)."""
        return await self.user_ids_for_broadcast()

    # --- баны ---

    async def ban(self, user_id: int, reason: str = "", banned_by: int | None = None) -> None:
        await self.db.execute(
            """
            INSERT INTO bans (user_id, reason, banned_at, banned_by) VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                reason = excluded.reason, banned_at = excluded.banned_at, banned_by = excluded.banned_by
            """,
            (user_id, reason, utc_now_iso(), banned_by),
        )

    async def unban(self, user_id: int) -> None:
        await self.db.execute("DELETE FROM bans WHERE user_id = ?", (user_id,))

    async def is_banned(self, user_id: int) -> bool:
        row = await self.db.fetchone("SELECT 1 FROM bans WHERE user_id = ?", (user_id,))
        return row is not None

    # --- загрузки ---

    async def add_download(
        self,
        *,
        user_id: int,
        chat_id: int,
        url: str,
        title: str | None,
        kind: str,
        quality: str | None,
        platform: str | None = None,
        format: str | None = None,
        status: str,
        file_size: int | None = None,
        error: str | None = None,
    ) -> int:
        return await self.db.execute(
            """
            INSERT INTO downloads
                (user_id, chat_id, url, title, kind, quality, platform, format, status, file_size, error, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id, chat_id, url, title, kind, quality, platform, format,
                status, file_size, error, utc_now_iso(),
            ),
        )

    async def user_downloads(self, user_id: int, limit: int = 10) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            """
            SELECT id, url, title, kind, quality, platform, format, status, file_size, created_at
            FROM downloads WHERE user_id = ?
            ORDER BY id DESC LIMIT ?
            """,
            (user_id, limit),
        )
        return [dict(row) for row in rows]

    async def get_download(self, download_id: int, user_id: int) -> dict[str, Any] | None:
        row = await self.db.fetchone(
            """
            SELECT id, user_id, url, title, kind, quality, platform, format, status, file_size, created_at
            FROM downloads WHERE id = ? AND user_id = ?
            """,
            (download_id, user_id),
        )
        return dict(row) if row else None

    async def delete_download(self, download_id: int, user_id: int) -> None:
        await self.db.execute(
            "DELETE FROM downloads WHERE id = ? AND user_id = ?",
            (download_id, user_id),
        )

    async def count_user_downloads_since(self, user_id: int, since_iso: str) -> int:
        return await self._scalar(
            "SELECT COUNT(*) FROM downloads WHERE user_id = ? AND created_at >= ? AND status != 'cancelled'",
            (user_id, since_iso),
        )

    async def count_downloads(self, status: str | None = None, since_iso: str | None = None) -> int:
        sql = "SELECT COUNT(*) FROM downloads WHERE 1=1"
        params: list[Any] = []
        if status:
            sql += " AND status = ?"
            params.append(status)
        if since_iso:
            sql += " AND created_at >= ?"
            params.append(since_iso)
        return await self._scalar(sql, tuple(params))

    async def top_platforms(self, limit: int = 5) -> list[tuple[str, int]]:
        rows = await self.db.fetchall(
            """
            SELECT COALESCE(NULLIF(platform, ''), 'Другая платформа') AS name, COUNT(*) AS cnt
            FROM downloads GROUP BY name ORDER BY cnt DESC LIMIT ?
            """,
            (limit,),
        )
        return [(str(row["name"]), int(row["cnt"])) for row in rows]

    async def top_formats(self, limit: int = 5) -> list[tuple[str, int]]:
        rows = await self.db.fetchall(
            """
            SELECT kind || ' ' || COALESCE(NULLIF(format, ''), '—') AS name, COUNT(*) AS cnt
            FROM downloads GROUP BY name ORDER BY cnt DESC LIMIT ?
            """,
            (limit,),
        )
        return [(str(row["name"]), int(row["cnt"])) for row in rows]

    # --- ошибки и журнал событий ---

    async def add_error(self, user_id: int | None, url: str | None, message: str) -> None:
        await self.db.execute(
            "INSERT INTO errors (user_id, url, message, created_at) VALUES (?, ?, ?, ?)",
            (user_id, url, (message or "")[:2000], utc_now_iso()),
        )

    async def list_errors(self, limit: int = 10) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT user_id, url, message, created_at FROM errors ORDER BY id DESC LIMIT ?", (limit,)
        )
        return [dict(row) for row in rows]

    async def add_event(self, user_id: int | None, kind: str, message: str) -> None:
        await self.db.execute(
            "INSERT INTO events (user_id, kind, message, created_at) VALUES (?, ?, ?, ?)",
            (user_id, kind, (message or "")[:1000], utc_now_iso()),
        )

    async def list_events(self, limit: int = 15) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT user_id, kind, message, created_at FROM events ORDER BY id DESC LIMIT ?", (limit,)
        )
        return [dict(row) for row in rows]

    # --- администраторы ---

    async def list_admins(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT user_id, permissions, added_by, added_at FROM admins ORDER BY added_at"
        )
        return [dict(row) for row in rows]

    async def get_admin(self, user_id: int) -> dict[str, Any] | None:
        row = await self.db.fetchone(
            "SELECT user_id, permissions, added_by, added_at FROM admins WHERE user_id = ?",
            (user_id,),
        )
        return dict(row) if row else None

    async def add_admin(self, user_id: int, permissions: str, added_by: int | None) -> None:
        await self.db.execute(
            """
            INSERT INTO admins (user_id, permissions, added_by, added_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET permissions = excluded.permissions
            """,
            (user_id, permissions, added_by, utc_now_iso()),
        )

    async def remove_admin(self, user_id: int) -> None:
        await self.db.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))

    # --- каналы обязательной подписки ---

    async def list_channels(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall("SELECT id, chat_id, title, added_by, created_at FROM channels ORDER BY id")
        return [dict(row) for row in rows]

    async def get_channel(self, cid: int) -> dict[str, Any] | None:
        row = await self.db.fetchone(
            "SELECT id, chat_id, title, added_by, created_at FROM channels WHERE id = ?", (cid,)
        )
        return dict(row) if row else None

    async def add_channel(self, chat_id: str, title: str | None, added_by: int | None) -> int:
        return await self.db.execute(
            """
            INSERT INTO channels (chat_id, title, added_by, created_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET title = excluded.title
            """,
            (chat_id, title, added_by, utc_now_iso()),
        )

    async def remove_channel(self, cid: int) -> None:
        await self.db.execute("DELETE FROM channels WHERE id = ?", (cid,))

    # --- рассылки ---

    async def create_broadcast(self, author_id: int, payload: str, total: int = 0) -> int:
        return await self.db.execute(
            "INSERT INTO broadcasts (author_id, status, payload, total, created_at) VALUES (?, 'draft', ?, ?, ?)",
            (author_id, payload, total, utc_now_iso()),
        )

    async def get_broadcast(self, bid: int) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT * FROM broadcasts WHERE id = ?", (bid,))
        return dict(row) if row else None

    async def update_broadcast(self, bid: int, **fields: Any) -> None:
        allowed = {"status", "total", "sent", "failed", "finished_at", "payload"}
        keys = [k for k in fields if k in allowed]
        if not keys:
            return
        sql = "UPDATE broadcasts SET " + ", ".join(f"{k} = ?" for k in keys) + " WHERE id = ?"
        await self.db.execute(sql, (*(fields[k] for k in keys), bid))

    async def list_broadcasts(self, limit: int = 5) -> list[dict[str, Any]]:
        rows = await self.db.fetchall("SELECT * FROM broadcasts ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(row) for row in rows]
