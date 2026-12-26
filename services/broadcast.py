"""Рассылки: отправка по базе с паузой, отменой и статистикой."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from dataclasses import dataclass, field

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database.repo import Repo
from services.limits import utc_now_iso

log = logging.getLogger(__name__)

ALLOWED_TYPES = {"text", "photo", "video", "document", "audio", "voice"}

_ANCHOR_RE = re.compile(r"<a\b[^>]*>.*?</a>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_MENTION_RE = re.compile(r"(?<![A-Za-z0-9_])@[A-Za-z][A-Za-z0-9_]{0,31}")


def linkify_mentions(text: str | None) -> str | None:
    """Превращает @username в кликабельные ссылки https://t.me/username.

    Существующие HTML-теги и ссылки <a>...</a> не трогает."""
    if not text:
        return text
    anchors: list[str] = []

    def protect_anchor(match: re.Match[str]) -> str:
        anchors.append(match.group(0))
        return f"\x00A{len(anchors) - 1}\x00"

    protected = _ANCHOR_RE.sub(protect_anchor, text)
    tags: list[str] = []

    def protect_tag(match: re.Match[str]) -> str:
        tags.append(match.group(0))
        return f"\x00T{len(tags) - 1}\x00"

    protected = _TAG_RE.sub(protect_tag, protected)

    def repl(match: re.Match[str]) -> str:
        username = match.group(0)[1:]
        return f'<a href="https://t.me/{username}">@{username}</a>'

    protected = _MENTION_RE.sub(repl, protected)
    for i, tag in enumerate(tags):
        protected = protected.replace(f"\x00T{i}\x00", tag)
    for i, anchor in enumerate(anchors):
        protected = protected.replace(f"\x00A{i}\x00", anchor)
    return protected


@dataclass
class BroadcastPayload:
    type: str = "text"
    text: str | None = None
    file_id: str | None = None
    caption: str | None = None
    buttons: list[list[dict[str, str]]] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(self.__dict__, ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str) -> BroadcastPayload:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("bad payload")
        kind = str(data.get("type") or "text")
        if kind not in ALLOWED_TYPES:
            kind = "text"
        buttons = data.get("buttons") or []
        clean_buttons: list[list[dict[str, str]]] = []
        for row in buttons:
            if not isinstance(row, list):
                continue
            clean_row = []
            for btn in row:
                if (
                    isinstance(btn, dict)
                    and isinstance(btn.get("text"), str)
                    and isinstance(btn.get("url"), str)
                    and btn["text"].strip()
                    and btn["url"].startswith(("http://", "https://"))
                ):
                    clean_row.append({"text": btn["text"][:64], "url": btn["url"]})
            if clean_row:
                clean_buttons.append(clean_row)
        return cls(
            type=kind,
            text=str(data["text"]) if data.get("text") else None,
            file_id=str(data["file_id"]) if data.get("file_id") else None,
            caption=str(data["caption"]) if data.get("caption") else None,
            buttons=clean_buttons,
        )

    def keyboard(self) -> InlineKeyboardMarkup | None:
        rows = [
            [InlineKeyboardButton(text=b["text"], url=b["url"]) for b in row]
            for row in self.buttons
            if row
        ]
        return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None

    def summary(self) -> str:
        names = {
            "text": "Текст",
            "photo": "Фото",
            "video": "Видео",
            "document": "Документ",
            "audio": "Аудио",
            "voice": "Голосовое",
        }
        parts = [names.get(self.type, self.type)]
        if self.caption:
            parts.append(f"подпись: {len(self.caption)} симв.")
        if self.text:
            parts.append(f"текст: {len(self.text)} симв.")
        if self.buttons:
            parts.append(f"кнопок: {sum(len(row) for row in self.buttons)}")
        return ", ".join(parts)


async def send_payload(bot: Bot, user_id: int, payload: BroadcastPayload) -> None:
    """Отправляет одно сообщение. Исключения пробрасываются наверх."""
    markup = payload.keyboard()
    text = linkify_mentions(payload.text)
    caption = linkify_mentions(payload.caption)
    if payload.type == "text":
        await bot.send_message(
            user_id,
            text or "",
            reply_markup=markup,
            disable_web_page_preview=True,
        )
        return
    file_id = payload.file_id or ""
    if payload.type == "photo":
        await bot.send_photo(user_id, file_id, caption=caption, reply_markup=markup)
    elif payload.type == "video":
        await bot.send_video(user_id, file_id, caption=caption, reply_markup=markup)
    elif payload.type == "document":
        await bot.send_document(user_id, file_id, caption=caption, reply_markup=markup)
    elif payload.type == "audio":
        await bot.send_audio(user_id, file_id, caption=caption, reply_markup=markup)
    elif payload.type == "voice":
        await bot.send_voice(user_id, file_id, caption=caption, reply_markup=markup)
    else:
        await bot.send_message(user_id, text or caption or "", reply_markup=markup, disable_web_page_preview=True)


class BroadcastManager:
    """Запускает рассылки в фоне и хранит их состояние."""

    def __init__(self, bot: Bot, repo: Repo, delay_seconds: float = 0.05) -> None:
        self.bot = bot
        self.repo = repo
        self.delay = max(0.0, delay_seconds)
        self._tasks: dict[int, asyncio.Task] = {}
        self._cancelled: set[int] = set()
        self._stats: dict[int, tuple[int, int, int]] = {}

    def stats(self, bid: int) -> tuple[int, int, int] | None:
        return self._stats.get(bid)

    def is_running(self, bid: int) -> bool:
        task = self._tasks.get(bid)
        return task is not None and not task.done()

    def cancel(self, bid: int) -> bool:
        if not self.is_running(bid):
            return False
        self._cancelled.add(bid)
        return True

    async def shutdown(self) -> None:
        for bid in list(self._tasks):
            self.cancel(bid)
        for task in list(self._tasks.values()):
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def start(self, bid: int, payload: BroadcastPayload, user_ids: list[int]) -> asyncio.Task:
        self._cancelled.discard(bid)
        task = asyncio.create_task(self._run(bid, payload, user_ids))
        self._tasks[bid] = task
        return task

    async def _run(self, bid: int, payload: BroadcastPayload, user_ids: list[int]) -> None:
        total = len(user_ids)
        sent = 0
        failed = 0
        self._stats[bid] = (total, sent, failed)
        await self.repo.update_broadcast(bid, status="sending", total=total, sent=0, failed=0)
        try:
            for user_id in user_ids:
                if bid in self._cancelled:
                    break
                try:
                    await send_payload(self.bot, user_id, payload)
                except TelegramRetryAfter as exc:
                    await asyncio.sleep(float(exc.retry_after) + 0.5)
                    try:
                        await send_payload(self.bot, user_id, payload)
                    except TelegramAPIError:
                        failed += 1
                    except Exception:  # noqa: BLE001
                        failed += 1
                    else:
                        sent += 1
                except TelegramAPIError:
                    # пользователь заблокировал бота или удалил аккаунт
                    failed += 1
                except Exception as exc:  # noqa: BLE001
                    log.warning("рассылка %s: ошибка для %s: %s", bid, user_id, exc)
                    failed += 1
                else:
                    sent += 1
                self._stats[bid] = (total, sent, failed)
                await self.repo.update_broadcast(bid, sent=sent, failed=failed)
                if self.delay:
                    await asyncio.sleep(self.delay)
        finally:
            cancelled = bid in self._cancelled
            status = "cancelled" if cancelled else "done"
            self._stats[bid] = (total, sent, failed)
            await self.repo.update_broadcast(
                bid, status=status, sent=sent, failed=failed, finished_at=utc_now_iso()
            )
            self._cancelled.discard(bid)

    async def wait_all(self) -> None:
        tasks = [t for t in self._tasks.values() if not t.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
