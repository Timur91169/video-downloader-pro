"""Фоновые задачи: очистка temp, проверка каналов, обновление yt-dlp."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path

from aiogram import Bot

from config import Settings
from database.repo import Repo
from services.storage import cleanup_over_limit, cleanup_stale, directory_size
from services.subscription import ChannelError, verify_channel
from services.updater import update_ytdlp

log = logging.getLogger(__name__)


def cleanup_once(temp_dir: Path, *, stale_seconds: float, max_bytes: int) -> tuple[int, int]:
    """Одна чистка: по возрасту и по размеру папки. Возвращает (по возрасту, по размеру)."""
    by_age = cleanup_stale(temp_dir, max_age_seconds=stale_seconds)
    by_size = cleanup_over_limit(temp_dir, max_bytes=max_bytes)
    return by_age, by_size


async def cleanup_loop(
    temp_dir: Path,
    *,
    interval_seconds: float,
    stale_seconds: float,
    max_bytes: int,
) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            by_age, by_size = cleanup_once(temp_dir, stale_seconds=stale_seconds, max_bytes=max_bytes)
            if by_age or by_size:
                log.info(
                    "Чистка temp: по возрасту %d, по размеру %d, осталось %d байт",
                    by_age, by_size, directory_size(temp_dir),
                )
        except Exception:  # noqa: BLE001
            log.exception("ошибка фоновой чистки temp")


async def check_channels_once(bot: Bot, repo: Repo, notifier) -> list[str]:
    """Проверяет, что бот всё ещё администратор во всех каналах подписки."""
    problems: list[str] = []
    for channel in await repo.list_channels():
        chat_id = str(channel["chat_id"])
        try:
            stored, title = await verify_channel(bot, chat_id)
        except ChannelError as exc:
            problems.append(f"{channel.get('title') or chat_id}: {exc}")
            continue
        if stored != chat_id or (channel.get("title") and title != channel.get("title")):
            title_text = title or stored
            await repo.db.execute(
                "UPDATE channels SET title = ? WHERE id = ?", (title_text, channel["id"])
            )
    if problems and notifier is not None:
        await notifier.notify("channels", "Проблемы с каналами подписки:\n" + "\n".join(problems))
    return problems


async def channels_loop(
    bot: Bot,
    repo: Repo,
    notifier,
    *,
    interval_seconds: float = 6 * 3600,
) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        with contextlib.suppress(Exception):
            await check_channels_once(bot, repo, notifier)


async def update_loop(
    bot: Bot, repo: Repo, settings: Settings, notifier, restart_event: asyncio.Event | None = None
) -> None:
    """Раз в 12 часов проверяет обновления yt-dlp (если включено в .env)."""
    while True:
        await asyncio.sleep(12 * 3600)
        if not settings.auto_update_ytdlp:
            continue
        try:
            ok, result = await update_ytdlp()
            await repo.add_event(None, "ytdlp", result)
            if ok and "обновлён" in result:
                await notifier.notify("ytdlp", f"Автообновление yt-dlp: {result}")
                if settings.restart_after_ytdlp_update and restart_event is not None:
                    log.info("Перезапуск после обновления yt-dlp.")
                    restart_event.set()
                    return
            elif not ok:
                await repo.add_error(None, None, f"yt-dlp update: {result}")
                await notifier.notify("ytdlp", f"Не удалось обновить yt-dlp: {result}")
        except Exception as exc:  # noqa: BLE001
            log.exception("ошибка автообновления yt-dlp")
            await notifier.notify("ytdlp", f"Ошибка автообновления yt-dlp: {exc}")


async def cancel_tasks(tasks: list[asyncio.Task]) -> None:
    for task in tasks:
        task.cancel()
    for task in tasks:
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
