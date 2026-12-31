from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import FSInputFile, InlineKeyboardMarkup, InputMediaPhoto, Message

from database.repo import Repo
from keyboards.user import retry_keyboard
from services.media import MediaDownloadError, MediaTooLarge, download_media_item
from services.progress import DownloadProgress
from services.transcode import TranscodeCancelled, VideoTranscoder
from services.ytdlp import (
    DownloadCancelledByUser,
    FormatSpec,
    MediaItem,
    YtdlpError,
    YtdlpService,
    candidate_specs,
    format_name,
    spec_label,
)
from utils import i18n
from utils.filecheck import UnsafeFile, validate_media_file
from utils.formatting import build_filename, human_size
from utils.links import shorten
from utils.ssrf import UrlBlocked

log = logging.getLogger(__name__)

TELEGRAM_TOO_BIG_MARKERS = (
    "too big",
    "file is too large",
    "file must be",
    "request entity too large",
)
DISK_RESERVE_BYTES = 64 * 1024 * 1024  # не начинаем загрузку, если осталось меньше
GALLERY_SPEC = FormatSpec("photo", "best", "")
PHOTO_MAX_BYTES = 10 * 1024 * 1024  # лимит Telegram на одно фото


@dataclass
class JobRequest:
    user_id: int
    chat_id: int
    url: str
    title: str
    kind: str
    quality: str
    max_file_size: int
    progress_message: Message
    lang: str = "ru"
    platform: str = ""
    notify: bool = True
    playlist_note: str | None = None
    items: tuple[MediaItem, ...] = ()


@dataclass
class JobResult:
    status: str  # sent | too_large | failed | cancelled
    spec: FormatSpec | None = None
    size: int | None = None
    key: str | None = None


@dataclass
class Attempt:
    spec: FormatSpec
    status: str  # ok | too_large | failed | cancelled
    size: int | None = None
    path: Path | None = None
    key: str | None = None
    detail: str | None = None


class JobCancelled(Exception):
    """Внутренний сигнал: пользователь отменил загрузку."""


class TelegramTooBig(Exception):
    """Telegram отказался принять файл, потому что он слишком большой."""


class DiskFull(Exception):
    """На сервере мало места."""


async def try_candidates(
    candidates: list[FormatSpec],
    attempt_fn: Callable[[FormatSpec], Awaitable[Attempt]],
) -> tuple[Attempt | None, list[Attempt]]:
    """Перебирает форматы, пока что-то не влезет.

    Возвращает (итоговая попытка или None, если все варианты слишком большие; все попытки).
    """
    attempts: list[Attempt] = []
    for spec in candidates:
        attempt = await attempt_fn(spec)
        attempts.append(attempt)
        if attempt.status == "ok":
            return attempt, attempts
        if attempt.status in ("failed", "cancelled"):
            return attempt, attempts
        # too_large — пробуем следующий вариант поменьше
    return None, attempts


_UNSET = object()


class Downloader:
    def __init__(
        self,
        *,
        yt: YtdlpService,
        repo: Repo,
        temp_dir: Path,
        per_user_limit: int = 2,
        global_limit: int = 3,
        edit_interval: float = 3.0,
        download_timeout: float = 600.0,
        progress_markup: Callable[[int], InlineKeyboardMarkup] | None = None,
        transcoder: VideoTranscoder | None = None,
    ) -> None:
        self.yt = yt
        self.repo = repo
        self.temp_dir = temp_dir
        self.per_user_limit = max(1, per_user_limit)
        self.global_limit = max(1, global_limit)
        self.edit_interval = edit_interval
        self.download_timeout = max(10.0, download_timeout)
        self.progress_markup = progress_markup
        self.transcoder = transcoder
        self._global_sem = asyncio.Semaphore(self.global_limit)
        self._user_sems: dict[int, asyncio.Semaphore] = {}
        self._tasks: dict[int, set[asyncio.Task]] = {}
        self._active_lock = asyncio.Lock()
        self._active = 0

    def apply_limits(
        self,
        *,
        per_user_limit: int | None = None,
        global_limit: int | None = None,
        download_timeout: float | None = None,
    ) -> None:
        """Применяет новые лимиты из админки без перезапуска бота."""
        if per_user_limit is not None:
            self.per_user_limit = max(1, per_user_limit)
            self._user_sems.clear()
        if global_limit is not None:
            self.global_limit = max(1, global_limit)
            self._global_sem = asyncio.Semaphore(self.global_limit)
        if download_timeout is not None:
            self.download_timeout = max(10.0, download_timeout)

    # --- очередь и отмена ---

    @property
    def active_count(self) -> int:
        return self._active

    @property
    def user_tasks(self) -> int:
        return sum(len(bucket) for bucket in self._tasks.values())

    def _user_sem(self, user_id: int) -> asyncio.Semaphore:
        sem = self._user_sems.get(user_id)
        if sem is None:
            sem = asyncio.Semaphore(self.per_user_limit)
            self._user_sems[user_id] = sem
        return sem

    def _register(self, user_id: int, task: asyncio.Task | None) -> None:
        if task is not None:
            self._tasks.setdefault(user_id, set()).add(task)

    def _unregister(self, user_id: int, task: asyncio.Task | None) -> None:
        if task is None:
            return
        bucket = self._tasks.get(user_id)
        if bucket:
            bucket.discard(task)
            if not bucket:
                self._tasks.pop(user_id, None)

    def cancel_user(self, user_id: int) -> int:
        tasks = [task for task in self._tasks.get(user_id, set()) if not task.done()]
        for task in tasks:
            task.cancel()
        return len(tasks)

    def has_active(self, user_id: int) -> bool:
        return any(not task.done() for task in self._tasks.get(user_id, set()))

    async def shutdown(self) -> None:
        for user_id in list(self._tasks):
            self.cancel_user(user_id)

    # --- основная работа ---

    async def perform(self, req: JobRequest) -> JobResult:
        progress = DownloadProgress()
        candidates = [GALLERY_SPEC] if req.kind == "gallery" else candidate_specs(req.kind, req.quality)
        workdir = self.temp_dir / uuid4().hex
        workdir.mkdir(parents=True, exist_ok=True)
        task = asyncio.current_task()
        self._register(req.user_id, task)
        try:
            return await self._perform(req, candidates, workdir, progress)
        except (asyncio.CancelledError, JobCancelled):
            progress.cancel()
            return await self._finish_cancelled(req)
        finally:
            self._unregister(req.user_id, task)
            shutil.rmtree(workdir, ignore_errors=True)

    async def _perform(
        self,
        req: JobRequest,
        candidates: list[FormatSpec],
        workdir: Path,
        progress: DownloadProgress,
    ) -> JobResult:
        if req.kind == "gallery":
            return await self._perform_gallery(req, workdir, progress)
        label = spec_label(candidates[0])
        title = req.title or "Видео"
        prefix = req.playlist_note or ""

        await self._edit(req, i18n.t(req.lang, "queued", title=title, label=label) + prefix)
        async with self._global_sem, self._user_sem(req.user_id):
            self._active += 1
            try:
                await self._edit(req, self._progress_text(req, title, label, progress, prefix))

                async def edit_progress() -> None:
                    await self._edit(req, self._progress_text(req, title, label, progress, prefix))

                async def attempt_fn(spec: FormatSpec) -> Attempt:
                    return await self._attempt(req, spec, workdir, progress, edit_progress)

                final, attempts = await try_candidates(candidates, attempt_fn)
            finally:
                self._active -= 1

        if final is not None and final.status == "ok" and final.spec is not None:
            await self._record(req, final.spec, "done", size=final.size)
            # Текст уже в подписи к файлу: служебное сообщение прогресса убираем,
            # чтобы не было второго сообщения с тем же текстом.
            await self._delete_progress(req)
            return JobResult("sent", final.spec, final.size)

        if final is not None and final.status == "failed":
            key = final.key or "download_failed"
            detail = final.detail or key
            log.warning("загрузка не удалась: url=%s key=%s detail=%s", req.url, key, detail)
            download_id = await self._record(req, final.spec, "failed", error=detail)
            with contextlib.suppress(Exception):
                await self.repo.add_error(req.user_id, req.url, detail)
            await self._edit(
                req,
                i18n.t(req.lang, key),
                reply_markup=retry_keyboard(req.lang, download_id),
            )
            return JobResult("failed", final.spec, key=key)

        too_large_sizes = [a.size for a in attempts if a.status == "too_large" and a.size]
        size = too_large_sizes[0] if too_large_sizes else None
        alternatives = len(candidates) > 1
        download_id = await self._record(req, candidates[0], "too_large", size=size, error=f"limit {req.max_file_size}")
        await self._edit(
            req,
            i18n.t(
                req.lang,
                "too_large",
                limit=human_size(req.max_file_size),
                hint=i18n.t(req.lang, "too_large_hint" if alternatives else "too_large_hint_auto"),
            ),
            reply_markup=retry_keyboard(req.lang, download_id),
        )
        return JobResult("too_large", candidates[0], size=size, key="too_large")

    async def _perform_gallery(
        self, req: JobRequest, workdir: Path, progress: DownloadProgress
    ) -> JobResult:
        title = req.title or "Видео"
        label = spec_label(GALLERY_SPEC)
        items = list(req.items)
        if not items:
            download_id = await self._record(req, GALLERY_SPEC, "failed", error="empty gallery")
            await self._edit(req, i18n.t(req.lang, "download_failed"), reply_markup=retry_keyboard(req.lang, download_id))
            return JobResult("failed", GALLERY_SPEC, key="download_failed")

        await self._edit(req, i18n.t(req.lang, "queued", title=title, label=label))
        async with self._global_sem, self._user_sem(req.user_id):
            self._active += 1
            try:
                await self._edit(req, self._progress_text(req, title, label, progress, ""))
                files, too_large = await self._fetch_gallery(req, items, workdir, progress)
            finally:
                self._active -= 1

        if not files:
            if too_large:
                download_id = await self._record(req, GALLERY_SPEC, "too_large", error=f"limit {req.max_file_size}")
                await self._edit(
                    req,
                    i18n.t(
                        req.lang,
                        "too_large",
                        limit=human_size(req.max_file_size),
                        hint=i18n.t(req.lang, "too_large_hint"),
                    ),
                    reply_markup=retry_keyboard(req.lang, download_id),
                )
                return JobResult("too_large", GALLERY_SPEC, key="too_large")
            download_id = await self._record(req, GALLERY_SPEC, "failed", error="no gallery files")
            with contextlib.suppress(Exception):
                await self.repo.add_error(req.user_id, req.url, "no gallery files")
            await self._edit(req, i18n.t(req.lang, "download_failed"), reply_markup=retry_keyboard(req.lang, download_id))
            return JobResult("failed", GALLERY_SPEC, key="download_failed")

        try:
            sent = await self._send_gallery(req, files)
        except TelegramAPIError as exc:
            log.warning("не удалось отправить файлы карусели: %s", exc)
            download_id = await self._record(req, GALLERY_SPEC, "failed", error=f"send_failed: {exc}")
            await self._edit(req, i18n.t(req.lang, "send_failed"), reply_markup=retry_keyboard(req.lang, download_id))
            return JobResult("failed", GALLERY_SPEC, key="send_failed")
        if sent == 0:
            download_id = await self._record(req, GALLERY_SPEC, "failed", error="send_failed")
            await self._edit(req, i18n.t(req.lang, "send_failed"), reply_markup=retry_keyboard(req.lang, download_id))
            return JobResult("failed", GALLERY_SPEC, key="send_failed")

        total_size = sum(path.stat().st_size for path, _kind in files)
        await self._record(req, GALLERY_SPEC, "done", size=total_size)
        await self._delete_progress(req)
        return JobResult("sent", GALLERY_SPEC, total_size)

    async def _fetch_gallery(
        self, req: JobRequest, items: list[MediaItem], workdir: Path, progress: DownloadProgress
    ) -> tuple[list[tuple[Path, str]], bool]:
        files: list[tuple[Path, str]] = []
        too_large = False
        total_items = len(items)
        for index, item in enumerate(items, start=1):
            if progress.cancelled:
                raise JobCancelled
            progress.hook(
                {"status": "downloading", "downloaded_bytes": index - 1, "total_bytes": total_items}
            )
            limit = min(req.max_file_size, PHOTO_MAX_BYTES) if item.kind == "photo" else req.max_file_size
            try:
                path = await asyncio.wait_for(
                    download_media_item(
                        item.url,
                        kind=item.kind,
                        headers=item.headers,
                        dest_dir=workdir,
                        stem=f"{item.kind}_{index:02d}",
                        max_bytes=limit,
                    ),
                    timeout=self.download_timeout,
                )
            except MediaTooLarge:
                too_large = True
                continue
            except (MediaDownloadError, UrlBlocked, TimeoutError) as exc:
                log.warning("не удалось скачать файл карусели: %s", exc)
                continue
            except asyncio.CancelledError:
                raise JobCancelled from None
            if path.stat().st_size > limit:
                too_large = True
                with contextlib.suppress(OSError):
                    path.unlink()
                continue
            try:
                validate_media_file(path, "image" if item.kind == "photo" else "video")
            except UnsafeFile as exc:
                log.warning("файл карусели отклонён проверкой безопасности: %s", exc)
                with contextlib.suppress(OSError):
                    path.unlink()
                continue
            files.append((path, item.kind))
        return files, too_large

    async def _send_gallery(self, req: JobRequest, files: list[tuple[Path, str]]) -> int:
        photos = [path for path, kind in files if kind == "photo"]
        videos = [path for path, kind in files if kind == "video"]
        caption = self._file_caption(req)
        msg = req.progress_message
        caption_sent = False
        sent = 0
        for start in range(0, len(photos), 10):
            chunk = photos[start : start + 10]
            media = []
            for path in chunk:
                item_caption = None
                if not caption_sent:
                    item_caption = caption
                    caption_sent = True
                media.append(InputMediaPhoto(media=FSInputFile(path), caption=item_caption, parse_mode="HTML"))
            if len(media) == 1:
                await msg.answer_photo(media[0].media, caption=media[0].caption, parse_mode="HTML")
            else:
                await msg.answer_media_group(media)
            sent += len(media)
        for path in videos:
            item_caption = None
            if not caption_sent:
                item_caption = caption
            try:
                await msg.answer_video(
                    video=FSInputFile(path), caption=item_caption, supports_streaming=True, parse_mode="HTML"
                )
            except TelegramBadRequest as exc:
                if any(marker in str(exc).lower() for marker in TELEGRAM_TOO_BIG_MARKERS):
                    continue
                raise
            caption_sent = True
            sent += 1
        return sent

    def _file_caption(self, req: JobRequest) -> str:
        caption = i18n.t(req.lang, "file_caption", title=shorten(req.title, 900))
        if req.playlist_note:
            caption += req.playlist_note
        return caption

    def _progress_text(
        self, req: JobRequest, title: str, label: str, progress: DownloadProgress, prefix: str
    ) -> str:
        state = progress.state
        if state.status == "processing":
            return i18n.t(req.lang, "processing", title=title, label=label) + prefix
        percent = f"{state.percent:.0f}%" if state.percent is not None else "…"
        bar = "█" * int((state.percent or 0) / 10) + "░" * (10 - int((state.percent or 0) / 10))
        downloaded = human_size(state.downloaded)
        total = f" / {human_size(state.total)}" if state.total else ""
        speed = f"· {human_size(state.speed)}/с" if state.speed else ""
        if state.status == "queued":
            return i18n.t(req.lang, "queued", title=title, label=label) + prefix
        return (
            i18n.t(
                req.lang,
                "downloading",
                title=title,
                label=label,
                bar=bar,
                percent=percent,
                downloaded=downloaded,
                total=total,
                speed=speed,
            )
            + prefix
        )

    def _has_disk_space(self, needed: int) -> bool:
        try:
            free = shutil.disk_usage(self.temp_dir).free
        except OSError:
            return False
        return free - DISK_RESERVE_BYTES > needed

    async def _attempt(
        self,
        req: JobRequest,
        spec: FormatSpec,
        workdir: Path,
        progress: DownloadProgress,
        edit_progress: Callable[[], Awaitable[None]],
    ) -> Attempt:
        spec_dir = workdir / uuid4().hex
        spec_dir.mkdir(parents=True, exist_ok=True)

        estimate = await self._estimate(req.url, spec)
        if estimate is not None and estimate > req.max_file_size:
            return Attempt(spec, "too_large", size=estimate)
        if not self._has_disk_space(estimate or min(req.max_file_size, DISK_RESERVE_BYTES)):
            return Attempt(spec, "failed", key="disk_full", detail="not enough disk space")

        last_error: Attempt | None = None
        for try_num in range(2):
            progress.reset()
            try:
                path = await self._await_with_progress(
                    lambda: self.yt.download(req.url, spec, spec_dir, progress),
                    progress,
                    edit_progress,
                )
            except DownloadCancelledByUser:
                raise JobCancelled from None
            except JobCancelled:
                raise
            except TimeoutError:
                return Attempt(spec, "failed", key="timeout", detail=f"timeout {self.download_timeout}s")
            except YtdlpError as exc:
                last_error = Attempt(spec, "failed", key=exc.key, detail=exc.detail)
                if exc.retryable and try_num == 0:
                    progress.cancel()  # сбрасываем флаг для новой попытки
                    progress.reset()
                    await asyncio.sleep(1.0)
                    continue
                return last_error
            except Exception as exc:  # noqa: BLE001 — не роняем задачу из-за неожиданной ошибки
                log.exception("неожиданная ошибка загрузки")
                return Attempt(spec, "failed", key="download_failed", detail=f"{type(exc).__name__}: {exc}")

            if path is None or not path.is_file():
                return Attempt(spec, "failed", key="download_failed", detail="no output file")

            size = path.stat().st_size
            if size > req.max_file_size:
                return Attempt(spec, "too_large", size=size, path=path)

            try:
                validate_media_file(path, spec.kind)
            except UnsafeFile as exc:
                log.warning("файл отклонён проверкой безопасности: %s", exc)
                return Attempt(spec, "failed", key="file_unsafe", detail=str(exc))

            # Приводим видео к стандартному виду (H.264 + AAC, mp4, faststart,
            # yuv420p) перед отправкой. Перекодирование можно пропустить, если
            # файл уже подходит. Учитываем отмену и таймаут загрузки.
            original_path = path
            if spec.kind == "video" and self.transcoder is not None:
                out_path = spec_dir / f"transcoded-{path.stem}.mp4"
                try:
                    path = await self.transcoder.transcode(
                        path,
                        out_path,
                        max_bytes=req.max_file_size,
                        cancel_check=lambda: progress.cancelled,
                        timeout=self.download_timeout,
                    )
                except TranscodeCancelled:
                    raise JobCancelled from None
                except TimeoutError:
                    return Attempt(spec, "failed", key="timeout", detail=f"timeout {self.download_timeout}s")
                except Exception as exc:  # noqa: BLE001
                    log.warning("перекодирование не удалось, отправляем оригинал: %s", exc)
                    path = original_path
                if path != original_path and path.is_file():
                    size = path.stat().st_size
                    if size > req.max_file_size:
                        return Attempt(spec, "too_large", size=size, path=path)
                    try:
                        validate_media_file(path, spec.kind)
                    except UnsafeFile as exc:
                        log.warning("файл после перекодирования отклонён: %s", exc)
                        return Attempt(spec, "failed", key="file_unsafe", detail=str(exc))

            size = path.stat().st_size if path.is_file() else size
            if size > req.max_file_size:
                return Attempt(spec, "too_large", size=size, path=path)

            try:
                await self._send(req, spec, path)
            except TelegramTooBig:
                return Attempt(spec, "too_large", size=size, detail="telegram too big")
            except TelegramAPIError as exc:
                return Attempt(spec, "failed", key="send_failed", detail=str(exc))
            return Attempt(spec, "ok", size=size, path=path)
        return last_error or Attempt(spec, "failed", key="download_failed")

    async def _estimate(self, url: str, spec: FormatSpec) -> int | None:
        try:
            return await asyncio.wait_for(self.yt.estimate(url, spec), timeout=60)
        except Exception:  # noqa: BLE001 — оценка не обязательна
            return None

    async def _await_with_progress(
        self,
        coro_factory: Callable[[], Awaitable[Path | None]],
        progress: DownloadProgress,
        edit_progress: Callable[[], Awaitable[None]],
    ) -> Path | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.download_timeout
        task = asyncio.ensure_future(coro_factory())
        try:
            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    progress.cancel()
                    task.cancel()
                    with contextlib.suppress(BaseException):
                        await asyncio.wait_for(task, timeout=10)
                    raise TimeoutError
                done, _ = await asyncio.wait({task}, timeout=min(self.edit_interval, remaining))
                if done:
                    return task.result()
                await edit_progress()
        except asyncio.CancelledError:
            progress.cancel()
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(asyncio.shield(task), timeout=20)
            if task.done():
                with contextlib.suppress(BaseException):
                    task.result()
            raise JobCancelled from None
        except TimeoutError:
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(task, timeout=5)
            raise

    async def _send(self, req: JobRequest, spec: FormatSpec, path: Path) -> None:
        ext = path.suffix.lower().lstrip(".")
        filename = build_filename(req.title, ext)
        caption = self._file_caption(req)
        file = FSInputFile(path, filename=filename)
        msg = req.progress_message
        try:
            if spec.kind == "audio" and ext in {"mp3", "m4a", "ogg", "opus", "flac", "wav"}:
                await msg.answer_audio(audio=file, caption=caption, parse_mode="HTML")
            elif spec.kind == "video" and ext in {"mp4", "mov", "mkv", "webm", "m4v"}:
                await msg.answer_video(video=file, caption=caption, supports_streaming=True, parse_mode="HTML")
            else:
                await msg.answer_document(document=file, caption=caption, parse_mode="HTML")
        except TelegramBadRequest as exc:
            if any(marker in str(exc).lower() for marker in TELEGRAM_TOO_BIG_MARKERS):
                raise TelegramTooBig(str(exc)) from exc
            raise

    async def _edit(
        self,
        req: JobRequest,
        text: str,
        *,
        remove_keyboard: bool = False,
        reply_markup: Any = _UNSET,
    ) -> None:
        if remove_keyboard:
            markup = None
        elif reply_markup is not _UNSET:
            markup = reply_markup
        else:
            markup = self.progress_markup(req.user_id) if self.progress_markup else None
        try:
            await req.progress_message.edit_text(text, reply_markup=markup)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                log.debug("не удалось обновить сообщение прогресса: %s", exc)
        except TelegramAPIError as exc:
            log.debug("не удалось обновить сообщение прогресса: %s", exc)

    async def _delete_progress(self, req: JobRequest) -> None:
        with contextlib.suppress(TelegramAPIError):
            await req.progress_message.delete()

    async def _finish_cancelled(self, req: JobRequest) -> JobResult:
        await self._record(req, None, "cancelled", error="cancelled")
        with contextlib.suppress(TelegramAPIError, asyncio.CancelledError):
            await req.progress_message.edit_text(i18n.t(req.lang, "cancelled"), reply_markup=None)
        return JobResult("cancelled", key="cancelled")

    async def _record(
        self,
        req: JobRequest,
        spec: FormatSpec | None,
        status: str,
        *,
        size: int | None = None,
        error: str | None = None,
    ) -> int | None:
        try:
            return await self.repo.add_download(
                user_id=req.user_id,
                chat_id=req.chat_id,
                url=req.url,
                title=req.title,
                kind=spec.kind if spec else req.kind,
                quality=spec.quality if spec else req.quality,
                platform=req.platform or None,
                format=format_name(spec) if spec else None,
                status=status,
                file_size=size,
                error=error,
            )
        except Exception:  # noqa: BLE001
            log.exception("не удалось сохранить запись о загрузке")
            return None
