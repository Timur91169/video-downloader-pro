"""Video Downloader PRO — запуск бота."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import logging.handlers
import os
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from admin import create_admin_router, create_public_admin_router
from config import ConfigError, Settings, load_settings
from database.db import Database
from database.repo import Repo
from downloader import Downloader
from handlers import download as download_handlers
from handlers import errors as errors_handlers
from handlers import user as user_handlers
from keyboards.user import progress_keyboard
from middleware.cancel import InputCancelMiddleware
from middleware.user import UserAccessMiddleware
from services.broadcast import BroadcastManager
from services.limits import AntiSpam, RateLimiter
from services.notifier import TechNotifier
from services.pending import PendingStore
from services.storage import cleanup_stale
from services.transcode import VideoTranscoder
from services.updater import update_ytdlp, ytdlp_version
from services.ytdlp import YtdlpService
from utils.support import DEFAULT_SETTINGS as SUPPORT_DEFAULTS
from workers.cleanup import cancel_tasks, channels_loop, cleanup_loop, update_loop

log = logging.getLogger(__name__)


def setup_logging(settings: Settings) -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    settings.log_file.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)

    file_handler = logging.handlers.RotatingFileHandler(
        settings.log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


async def main() -> None:
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"Ошибка настроек: {exc}")
        raise SystemExit(1) from None

    setup_logging(settings)
    log.info("Запуск Video Downloader PRO. yt-dlp: %s", ytdlp_version())

    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    removed = cleanup_stale(settings.temp_dir, max_age_seconds=None)
    if removed:
        log.info("Чистка при старте: удалено старых объектов — %d", removed)

    db = Database(settings.db_path)
    await db.connect()
    repo = Repo(db)
    await repo.ensure_defaults(
        {
            "daily_limit": settings.daily_limit,
            "max_file_size_mb": settings.max_file_size_mb,
            "max_tasks_per_user": settings.max_tasks_per_user,
            "max_global_tasks": settings.max_global_tasks,
            "download_timeout_seconds": settings.download_timeout_seconds,
            "maintenance": "0",
            "downloads_enabled": "1",
            "subscription_enabled": "0",
            "subscription_text": "",
            "welcome_text": "",
            "about_text": "",
            "new_user_notify_text": "",
            "notify_new_users": "1",
            **SUPPORT_DEFAULTS,
        }
    )

    bot = Bot(token=settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    yt = YtdlpService(
        settings.temp_dir,
        socket_timeout=settings.socket_timeout,
        cookies_file=settings.ytdlp_cookies_file,
    )
    transcoder = VideoTranscoder()
    if not transcoder.available:
        transcoder = None
        log.warning("ffmpeg/ffprobe не найдены, перекодирование видео отключено")
    downloader = Downloader(
        yt=yt,
        repo=repo,
        temp_dir=settings.temp_dir,
        per_user_limit=await repo.get_int_setting("max_tasks_per_user", settings.max_tasks_per_user),
        global_limit=await repo.get_int_setting("max_global_tasks", settings.max_global_tasks),
        download_timeout=await repo.get_int_setting("download_timeout_seconds", settings.download_timeout_seconds),
        progress_markup=progress_keyboard,
        transcoder=transcoder,
    )
    pending = PendingStore()
    antispam = AntiSpam(float(await repo.get_setting("cooldown_seconds") or settings.cooldown_seconds))
    limiter = RateLimiter(settings.rate_limit_count, settings.rate_limit_window_seconds)
    notifier = TechNotifier(bot, settings.owner_id)
    broadcast = BroadcastManager(bot, repo, delay_seconds=settings.broadcast_delay_seconds)

    dp = Dispatcher(
        storage=MemoryStorage(),
        bot=bot,
        settings=settings,
        repo=repo,
        yt=yt,
        downloader=downloader,
        pending=pending,
        antispam=antispam,
        notifier=notifier,
        broadcast=broadcast,
    )
    access = UserAccessMiddleware(settings, antispam, limiter)
    cancel = InputCancelMiddleware()
    dp.message.outer_middleware(access)
    dp.message.outer_middleware(cancel)
    dp.callback_query.outer_middleware(access)
    dp.callback_query.outer_middleware(cancel)

    dp.include_router(create_admin_router())
    dp.include_router(create_public_admin_router())
    dp.include_router(errors_handlers.create_errors_router())
    dp.include_router(download_handlers.router)
    dp.include_router(user_handlers.router)

    restart_event = asyncio.Event()

    async def startup() -> None:
        if settings.auto_update_ytdlp:
            try:
                ok, result = await update_ytdlp()
                log.info("Автообновление yt-dlp: %s", result)
                await repo.add_event(None, "ytdlp", result)
                if not ok:
                    await repo.add_error(None, None, f"yt-dlp update: {result}")
                    await notifier.notify("ytdlp", f"Не удалось обновить yt-dlp: {result}")
                elif settings.restart_after_ytdlp_update and "обновлён" in result:
                    restart_event.set()
            except Exception as exc:  # noqa: BLE001
                log.exception("ошибка стартового обновления yt-dlp")
                await notifier.notify("ytdlp", f"Ошибка автообновления yt-dlp: {exc}")
        else:
            log.info("Автообновление yt-dlp отключено.")
        await repo.add_event(None, "start", f"бот запущен, yt-dlp {ytdlp_version()}")

    async def restart_loop() -> None:
        if settings.restart_interval_seconds <= 0:
            return
        await asyncio.sleep(settings.restart_interval_seconds)
        log.info("Плановый перезапуск по таймеру (%s сек).", settings.restart_interval_seconds)
        restart_event.set()

    tasks = [
        asyncio.create_task(startup()),
        asyncio.create_task(
            cleanup_loop(
                settings.temp_dir,
                interval_seconds=settings.cleanup_interval_seconds,
                stale_seconds=settings.stale_file_seconds,
                max_bytes=settings.temp_max_mb * 1024 * 1024,
            )
        ),
        asyncio.create_task(channels_loop(bot, repo, notifier)),
        asyncio.create_task(update_loop(bot, repo, settings, notifier, restart_event)),
        asyncio.create_task(restart_loop()),
    ]

    async def stop_on_restart() -> None:
        await restart_event.wait()
        with contextlib.suppress(Exception):
            await dp.stop_polling()

    restart_watcher = asyncio.create_task(stop_on_restart())
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        restart_watcher.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await restart_watcher
        await cancel_tasks(tasks)
        await broadcast.shutdown()
        await downloader.shutdown()
        await bot.session.close()
        await db.close()
        log.info("Бот остановлен.")
        if restart_event.is_set():
            log.info("Перезапуск процесса...")
            os.execv(sys.executable, [sys.executable, *sys.argv])


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
    sys.exit(0)
