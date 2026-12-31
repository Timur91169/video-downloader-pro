from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Filter
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from config import Settings
from database.repo import Repo
from downloader import Downloader, JobRequest, JobResult
from keyboards.user import audio_keyboard, card_keyboard
from services.limits import (
    can_download,
    day_bounds_iso,
    effective_max_size_bytes,
    is_admin,
)
from services.media import fetch_preview
from services.pending import PendingItem, PendingStore
from services.permissions import AdminContext
from services.ytdlp import (
    MAX_PLAYLIST_ITEMS,
    MediaInfo,
    YtdlpError,
    YtdlpService,
    is_quality_available,
    resolve_preferences,
)
from utils import i18n
from utils.formatting import human_duration, human_size
from utils.i18n import quality_name
from utils.links import extract_urls, shorten
from utils.ssrf import UrlBlocked, ensure_safe_url

log = logging.getLogger(__name__)

router = Router(name="download")


class HasLink(Filter):
    async def __call__(self, message: Message) -> bool | dict[str, Any]:
        if not message.text or message.text.startswith("/"):
            return False
        urls = extract_urls(message.text)
        if not urls:
            return False
        return {"urls": urls}


def _error_key_for_block(exc: UrlBlocked) -> str:
    if exc.reason in {"private", "credentials", "port"}:
        return "ssrf_blocked"
    return "link_invalid"


async def _is_admin_user(repo: Repo, settings: Settings, user_id: int, admin: AdminContext | None) -> bool:
    if admin is not None:
        return True
    return is_admin(user_id, set(settings.admin_ids) | {settings.owner_id})


async def _limit_check(repo: Repo, settings: Settings, user_id: int, admin_bypass: bool) -> tuple[bool, int]:
    daily_limit = await repo.get_int_setting("daily_limit", settings.daily_limit)
    if admin_bypass:
        return True, daily_limit
    day_start, _ = day_bounds_iso(tz_name=settings.timezone)
    used = await repo.count_user_downloads_since(user_id, day_start)
    return can_download(used, daily_limit), daily_limit


def card_caption(lang: str, info: MediaInfo, prefs: Any) -> str:
    title = shorten(info.title, 120)
    if info.is_gallery:
        photos = sum(1 for item in info.items if item.kind == "photo")
        videos = sum(1 for item in info.items if item.kind == "video")
        return i18n.t(
            lang,
            "card_gallery",
            title=title,
            platform=info.platform,
            author=info.uploader or "â€”",
            photos=photos,
            videos=videos,
        )
    if info.is_playlist:
        count = info.playlist_total or len(info.entries)
        key = "card_playlist_truncated" if info.truncated else "card_playlist"
        return (
            f"ğŸ“š <b>{title}</b>\n\n"
            f"ğŸŒ {info.platform}\n"
            f"ğŸ‘¤ {info.uploader or 'â€”'}\n"
            + i18n.t(lang, key, count=count, limit=MAX_PLAYLIST_ITEMS)
        )
    quality_names = [quality_name(lang, q) for q in info.qualities]
    if info.has_video:
        quality_names.append(quality_name(lang, "audio"))
    author = info.uploader or "â€”"
    text = i18n.t(
        lang,
        "card_caption",
        title=title,
        platform=info.platform,
        author=author,
        duration=human_duration(info.duration),
        qualities=", ".join(quality_names) or "â€”",
    )
    pref_quality = getattr(prefs, "pref_quality", "auto") if prefs else "auto"
    hint_key = "best" if pref_quality in ("auto", "") else str(pref_quality)
    hint = info.size_hints.get(hint_key)
    if hint is None:
        hint = info.size_hints.get("best")
    if hint:
        text += "\n" + i18n.t(lang, "card_size", size=human_size(hint))
    else:
        text += "\n" + i18n.t(lang, "card_size_unknown")
    return text


@router.message(HasLink())
async def on_link(
    message: Message,
    urls: list[str],
    repo: Repo,
    settings: Settings,
    yt: YtdlpService,
    pending: PendingStore,
    lang: str,
    admin: AdminContext | None,
) -> None:
    user = message.from_user
    if user is None:
        return
    if not await _is_admin_user(repo, settings, user.id, admin) and not await repo.get_bool_setting("downloads_enabled", True):
        await message.reply(i18n.t(lang, "downloads_disabled"))
        return
    url = urls[0]
    try:
        url = await ensure_safe_url(url)
    except UrlBlocked as exc:
        await message.reply(i18n.t(lang, _error_key_for_block(exc)))
        await repo.add_event(user.id, "security", f"ÑÑÑ‹Ğ»ĞºĞ° Ğ¾Ñ‚ĞºĞ»Ğ¾Ğ½ĞµĞ½Ğ°: {exc.reason}")
        return

    bypass = await _is_admin_user(repo, settings, user.id, admin)
    allowed, daily_limit = await _limit_check(repo, settings, user.id, bypass)
    if not allowed:
        await message.reply(i18n.t(lang, "daily_limit", limit=daily_limit))
        return

    placeholder = await message.reply(i18n.t(lang, "looking"))
    try:
        info = await asyncio.wait_for(yt.fetch_info(url), timeout=settings.meta_timeout_seconds)
    except TimeoutError:
        await _edit_placeholder(placeholder, i18n.t(lang, "timeout"))
        await repo.add_error(user.id, url, "fetch_info timeout")
        return
    except YtdlpError as exc:
        log.warning("yt-dlp fetch_info: %s", exc.detail)
        await _edit_placeholder(placeholder, i18n.t(lang, exc.key))
        await repo.add_error(user.id, url, exc.detail)
        return
    except Exception as exc:  # noqa: BLE001
        log.exception("Ğ¾ÑˆĞ¸Ğ±ĞºĞ° Ğ¿Ğ¾Ğ»ÑƒÑ‡ĞµĞ½Ğ¸Ñ Ğ¸Ğ½Ñ„Ğ¾Ñ€Ğ¼Ğ°Ñ†Ğ¸Ğ¸")
        await _edit_placeholder(placeholder, i18n.t(lang, "download_failed"))
        await repo.add_error(user.id, url, f"{type(exc).__name__}: {exc}")
        return
    
    if info.is_playlist and not info.entries:
        await _edit_placeholder(placeholder, i18n.t(lang, "unavailable"))
        return
     
    prefs = await repo.get_prefs(user.id)
    item = pending.add(user_id=user.id, chat_id=message.chat.id, url=url, info=info)
    caption = card_caption(lang, info, prefs)
    markup = card_keyboard(lang, item.token, info, prefs)
    # ĞĞ±Ğ»Ğ¾Ğ¶ĞºÑƒ ÑĞºĞ°Ñ‡Ğ¸Ğ²Ğ°ĞµĞ¼ ÑĞ°Ğ¼Ğ¸ Ğ¸ Ğ¿Ñ€Ğ¸ĞºÑ€ĞµĞ¿Ğ»ÑĞµĞ¼ Ğº ĞºĞ°Ñ€Ñ‚Ğ¾Ñ‡ĞºĞµ: Ñ‚Ğ°Ğº Ğ¾Ğ½Ğ° Ğ¿Ñ€Ğ¸Ñ…Ğ¾Ğ´Ğ¸Ñ‚ ÑÑ€Ğ°Ğ·Ñƒ
    # Ğ¾Ğ´Ğ½Ğ¸Ğ¼ ÑĞ¾Ğ¾Ğ±Ñ‰ĞµĞ½Ğ¸ĞµĞ¼ Ñ ĞºĞ½Ğ¾Ğ¿ĞºĞ°Ğ¼Ğ¸, Ğ±ĞµĞ· Ğ¾Ñ‚Ğ´ĞµĞ»ÑŒĞ½Ğ¾Ğ³Ğ¾ Ñ„Ğ°Ğ¹Ğ»Ğ° Ğ¸ Ğ±ĞµĞ· Ğ¾ÑˆĞ¸Ğ±Ğ¾Ğº Telegram.
    preview = await fetch_preview(info.thumbnail) if info.thumbnail else None
    photo_message = None
    if preview is not None:
        with contextlib.suppress(TelegramAPIError):
            photo_message = await message.answer_photo(
                BufferedInputFile(preview, filename="preview.jpg"),
                caption=caption,
                reply_markup=markup,
            )
    if photo_message is not None:
        with contextlib.suppress(TelegramAPIError):
            await placeholder.delete()
    else:
        await _edit_placeholder(placeholder, caption, markup)


async def _edit_placeholder(message: Message, text: str, markup=None) -> None:
    with contextlib.suppress(TelegramAPIError):
        await message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
        return
    with contextlib.suppress(TelegramAPIError):
        await message.answer(text, reply_markup=markup, disable_web_page_preview=True)


def _item_or_alert(callback: CallbackQuery, pending: PendingStore, lang: str) -> PendingItem | None:
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else ""
    item = pending.get(token)
    if item is None:
        return None
    if item.user_id != callback.from_user.id:
        return None
    return item


@router.callback_query(F.data.startswith("q:"))
async def cb_quality(
    callback: CallbackQuery,
    pending: PendingStore,
    repo: Repo,
    settings: Settings,
    downloader: Downloader,
    lang: str,
    admin: AdminContext | None,
) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) < 3:
        await callback.answer()
        return
    item = _item_or_alert(callback, pending, lang)
    if item is None:
        await callback.answer(i18n.t(lang, "card_expired"), show_alert=True)
        return
    choice = parts[2]
    info = item.info
    if info.is_gallery:
        if choice not in ("best", "auto", "gallery"):
            await callback.answer(i18n.t(lang, "quality_missing"), show_alert=True)
            return
        await callback.answer()
        prefs = await repo.get_prefs(callback.from_user.id)
        await _start_download(callback, item, "gallery", "best", repo, settings, downloader, lang, admin, prefs)
        return
    if choice == "back":
        await callback.answer()
        with contextlib.suppress(TelegramAPIError):
            await callback.message.edit_reply_markup(
                reply_markup=card_keyboard(lang, item.token, info, await repo.get_prefs(callback.from_user.id))
            )
        return
    if choice == "audio":
        await callback.answer()
        with contextlib.suppress(TelegramAPIError):
            await callback.message.edit_reply_markup(reply_markup=audio_keyboard(lang, item.token))
        return

    prefs = await repo.get_prefs(callback.from_user.id)
    if choice == "auto":
        kind, quality = resolve_preferences("video", "auto", prefs)
        if kind == "video" and quality not in ("best", "auto") and quality not in info.qualities:
            quality = "best"
    elif choice in ("best", "1080", "720", "480", "360"):
        if not is_quality_available(info, choice):
            await callback.answer(i18n.t(lang, "quality_missing"), show_alert=True)
            return
        kind, quality = "video", choice
    else:
        await callback.answer(i18n.t(lang, "quality_missing"), show_alert=True)
        return

    if kind == "audio":
        await callback.answer()
        with contextlib.suppress(TelegramAPIError):
            await callback.message.edit_reply_markup(reply_markup=audio_keyboard(lang, item.token))
        return
    await callback.answer()
    await _start_download(callback, item, "video", quality, repo, settings, downloader, lang, admin, prefs)


@router.callback_query(F.data.startswith("qa:"))
async def cb_audio_format(
    callback: CallbackQuery,
    pending: PendingStore,
    repo: Repo,
    settings: Settings,
    downloader: Downloader,
    lang: str,
    admin: AdminContext | None,
) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) < 3 or parts[2] not in ("m4a", "mp3"):
        await callback.answer()
        return
    item = _item_or_alert(callback, pending, lang)
    if item is None:
        await callback.answer(i18n.t(lang, "card_expired"), show_alert=True)
        return
    await callback.answer()
    prefs = await repo.get_prefs(callback.from_user.id)
    await _start_download(callback, item, "audio", parts[2], repo, settings, downloader, lang, admin, prefs)


async def _start_download(
    callback: CallbackQuery,
    item: PendingItem,
    kind: str,
    quality: str,
    repo: Repo,
    settings: Settings,
    downloader: Downloader,
    lang: str,
    admin: AdminContext | None,
    prefs: Any,
) -> None:
    user = callback.from_user
    if not await repo.get_bool_setting("downloads_enabled", True):
        await callback.answer(i18n.t(lang, "downloads_disabled"), show_alert=True)
        return
    bypass = await _is_admin_user(repo, settings, user.id, admin)
    allowed, daily_limit = await _limit_check(repo, settings, user.id, bypass)
    if not allowed:
        await callback.answer(i18n.t(lang, "daily_limit", limit=daily_limit), show_alert=True)
        return
    
    with contextlib.suppress(TelegramAPIError):
        await callback.message.edit_reply_markup(reply_markup=None)
    
    max_size_mb = await repo.get_int_setting(max_file_size_mb", settings.max_file_size_mb)
    chat_id = callback.message.chat.id
    progress = await callback.message.answer(i18n.t(lang, "queue_wait"))
    req = JobRequest(
        user_id=user.id,
        chat_id=chat_id,
        url=item.url,
        title=item.info.title,
        kind=kind,
        quality=quality,
        max_file_size=effective_max_size_bytes(max_size_mb),
        progress_message=progress,
        lang=lang,
        platform=item.info.platform,
        notify=bool(getattr(prefs, "notifications", True)),
        items=item.info.items if item.info.is_gallery else (),
    )
    asyncio.create_task(downloader.perform(req))


@router.callback_query(F.data.startswith("pl:"))
async def cb_playlist(
    callback: CallbackQuery,
    pending: PendingStore,
    repo: Repo,
    settings: Settings,
    downloader: Downloader,
    lang: str,
    admin: AdminContext | None,
) -> None:
    item = _item_or_alert(callback, pending, lang)
    if item is None:
        await callback.answer(i18n.t(lang, "card_expired"), show_alert=True)
        return
    user = callback.from_user
    bypass = await _isp_admin_user(repo, settings, user.id, admin)
    if not bypass and not await repo.get_bool_setting("downloads_enabled", True):
        await callback.answer(i18n.t(lang, "downloads_disabled"), show_alert=True)
        return
    allowed, daily_limit = await _limit_check(repo, settings, user.id, bypass)
    if not allowed:
        await callback.answer(i18n.t(lang, "daily_limit", limit=daily_limit), show_alert=True)
        return
    await callback.answer()
    with contextlib.suppress(TelegramAPIError):
        await callback.message.edit_reply_markup(reply_markup=None)
    prefs = await repo.get_prefs(user.id)
    entries = item.info.entries[:MAX_PLAYLIST_ITEMS]
    asyncio.create_task(
        _run_playlist(callback.message, item, entries, repo, settings, downloader, lang, admin, prefs)
    )


async def _run_playlist(
    card: Message,
    item: PendingItem,
    entries,
    repo: Repo,
    settings: Settings,
    downloader: Downloader,
    lang: str,
    admin: AdminContext | None,
    prefs: Any,
) -> None:
    total = len(entries)
    await card.answer(i18n.t(lang, "playlist_started", title=shorten(item.info.title, 80), count=total))
    max_size_mb = await repo.get_int_setting("max_file_size_mb", settings.max_file_size_mb)
    max_size = effective_max_size_bytes(max_size_mb)
    kind, quality = resolve_preferences("video", "auto", prefs)
    sent = 0
    failures: list[str] = []
    for index, entry in enumerate(entries, start=1):
        bypass = await _isp_admin_user(repo, settings, item.user_id, admin)
        allowed, _ = await _limit_check(repo, settings, item.user_id, bypass)
        if not allowed:
            failures.append(i18n.t(lang, "playlist_single_fail", index=index, reason=i18n.t(lang, "daily_limit", limit="â€”")))
            break
        progress = await card.answer(
            f"{index}/{total} Â· {shorten(entry.title, 80)}"
        )
        req = JobRequest(
            user_id=item.user_id,
            chat_id=card.chat.id,
            url=entry.url,
            title=entry.title,
            kind=kind,
            quality=quality,
            max_file_size=max_size,
            progress_message=progress,
            lang=lang,
            platform=item.info.platform,
            notify=False,
            playlist_note=f"\nğŸ“š {index}/{total}",
        )
        result: JobResult = await downloader.perform(req)
        if result.status == "sent":
            sent += 1
        else:
            failures.append(
                i18n.t(
                    lang,
                    "playlist_single_fail",
                    index=index,
                    reason=i18n.t(lang, result.key or "download_failed"),
                )
            )
        await asyncio.sleep(0.3)
    summary = i18n.t(lang, "playlist_done", sent=sent, failed=total - sent)
    with contextlib.suppress(TelegramAPIError):
        await card.answer(summary + ("\n" + "\n".join(failures[:5]) if failures else ""))


@router.callback_query(F.data.startswith("dlr:"))
async def cb_repeat(
    callback: CallbackQuery,
    repo: Repo,
    settings: Settings,
    yt: YtdlpService,
    downloader: Downloader,
    lang: str,
    admin: AdminContext | None,
) -> None:
    """ĞŸĞ¾Ğ²Ñ‚Ğ¾Ñ€ÑĞµÑ‚ ÑĞºĞ°Ñ‡Ğ¸Ğ²Ğ°Ğ½Ğ¸Ğµ Ğ·Ğ°Ğ¿Ğ¸ÑĞ¸ Ğ¸Ğ· Ğ¸ÑÑ‚Ğ¾Ñ€Ğ¸Ğ¸ Ğ² Ñ‚Ğ¾Ğ¼ Ğ¶Ğµ ĞºĞ°Ñ‡ĞµÑÑ‚Ğ²Ğµ."""
    parts = (callback.data or "").split(":")
    try:
        download_id = int(parts[1])
    except (IndexError, ValueError):
        await callback.answer()
        return
    user = callback.from_user
    row = await repo.get_download(download_id, user.id)
    if row is None:
        await callback.answer(i18n.t(lang, "downloads_not_found"), show_alert=True)
        return
    bypass = await _is_admin_user(repo, settings, user.id, admin)
    if not bypass and not await repo.get_bool_setting("downloads_enabled", True):
        await callback.answer(i18n.t(lang, "downloads_disabled"), show_alert=True)
        return
    allowed, daily_limit = await _limit_check(repo, settings, user.id, bypass)
    if not allowed:
        await callback.answer(i18n.t(lang, "daily_limit", limit=daily_limit), show_alert=True)
        return
    url = str(row.get("url") or "")
    try:
        url = await ensure_safe_url(url)
    except UrlBlocked as exc:
        await callback.answer(i18n.t(lang, _error_key_for_block(exc)), show_alert=True)
        await repo.add_event(user.id, "security", f"Ğ¿Ğ¾Ğ²Ñ‚Ğ¾Ñ€ ÑÑÑ‹Ğ»ĞºĞ¸ Ğ¾Ñ‚ĞºĞ»Ğ¾Ğ½Ñ‘Ğ½: {exc.reason}")
        return
    await callback.answer()
    chat_id = callback.message.chat.id
    placeholder = await callback.message.answer(i18n.t(lang, "looking"))
    try:
        info = await asyncio.wait_for(yt.fetch_info(url), timeout=settings.meta_timeout_seconds)
    except TimeoutError:
        await _edit_placeholder(placeholder, i18n.t(lang, "timeout"))
        await repo.add_error(user.id, url, "repeat fetch_info timeout")
        return
    except YtdlpError as exc:
        log.warning("yt-dlp fetch_info (Ğ¿Ğ¾Ğ²Ñ‚Ğ¾Ñ€: %s","exc.detail)
        await _edit_placeholder(placeholder, i18n.t(lang, exc.key))
        await repo.add_error(user.id, url, exc.detail)
        return
    except Exception as exc:  # noqa: BLE001
        log.exception("-í­ıí½=}]İòİMíÍm‚ı‚ıí--íR"¢v—BöVF—E÷Æ6V†öÆFW"‡Æ6V†öÆFW"Â“†âçB†ÆærÂ&F÷væÆöEöf–ÆVB"’¢v—B&WòæFEöW'&÷"‡W6W"æ–BÂW&ÂÂb'·G—R†W†2’åõöæÖUõ÷Ó¢¶W†7Ò"¢&WGW&à¢ ¢¶–æBÒ7G"‡&÷rævWB‚&¶–æB"’÷"'f–FVò"¢VÆ—G’Ò7G"‡&÷rævWB‚'VÆ—G’"’÷"&&W7B ¢&Vg2Òv—B&WòævWE÷&Vg2‡W6W"æ–B¢—FV×3¢GWÆRÒ‚¢–b–æfòæ—5övÆÆW'’÷"¶–æB–â‚&vÆÆW'’"Â'†÷Fò"“ ¢–bæ÷B–æfòæ—5övÆÆW'“ ¢v—BöVF—E÷Æ6V†öÆFW"‡Æ6V†öÆFW"Â“†âçB†ÆærÂ'Væf–Æ&ÆR"’¢&WGW&à¢¶–æBÂVÆ—G’Â—FV×2Ò&vÆÆW'’"Â&&W7B"Â–æfòæ—FV×0¢VÆ–b¶–æBÓÒ&VF–ò# ¢–bVÆ—G’æ÷B–â‚&×2"Â&ÓF"“ ¢G'“ ¢¶–æBÂVÆ—G’Ò&W6öÇfU÷&VfW&Væ6W2‚&VF–ò"Â&WFò"Â&Vg2¢W†6WBW†6WF–öã ¢70¢VÇ6S ¢G'“ ¢¶–æBÒ'f–FVò ¢–bVÆ—G’ÓÒ&WFò# ¢¶–æBÂVÆ—G’Ò&W6öÇfU÷&VfW&Væ6W2‚'f–FVò"Â&WFò"Â&Vg2¢–bæ÷B—5÷VÆ—G•öf–Æ&ÆR†–æfòÂVÆ—G’“ ¢v—BöVF—E÷Æ6V†öÆFW"‡Æ6V†öÆFW"Â“†âçB†ÆærÂ'VÆ—G•öÖ—76–ær"’¢&WGW&à¢W†6WBW†6WF–öã ¢70 ¢Ö…÷6—¦UöÖ"Òv—B&WòævWEö–çE÷6WGF–ær‚&Ö…öf–ÆU÷6—¦UöÖ""Â6WGF–æw2æÖ…öf–ÆU÷6—¦UöÖ"¢&WÒ¦ö%&WVW7B€¢W6W%ö–C×W6W"æ–BÀ¢6†Eö–CÖ6†Eö–BÀ¢W&Ã×W&ÂÀ¢F—FÆSÖ–æfòçF—FÆRÀ¢¶–æCÖ¶–æBÀ¢VÆ—G“×VÆ—G’À¢Ö…öf–ÆU÷6—¦SÖVffV7F—fUöÖ…÷6—¦Uö'—FW2†Ö…÷6—¦UöÖ"’À¢&öw&W75öÖW76vS×Æ6V†öÆFW"À¢ÆæsÖÆærÀ¢ÆFf÷&ÓÖ–æfòçÆFf÷&ÒÀ¢æ÷F–g“Ö&ööÂ†vWFGG"‡&Vg2Â&æ÷F–f–6F–öç2"ÂG'VR’’À¢—FV×3Ö—FV×2À¢¢7–æ6–òæ7&VFU÷F6²†F÷væÆöFW"çW&f÷&Ò‡&W’  ¤&÷WFW"æ6ÆÆ&6µ÷VW'’„bæFFç7F'G7v—F‚‚&3¢"’¦7–æ2FVb6%ö6æ6VÂ†6ÆÆ&6³¢6ÆÆ&6µVW'’ÂF÷væÆöFW#¢F÷væÆöFW"ÂÆæs¢7G"’ÓâæöæS ¢'G2Ò†6ÆÆ&6²æFF÷"""’ç7Æ—B‚#¢"¢G'“ ¢F&vWBÒ–çB‡'G5³Ò¢W†6WB„–æFW„W'&÷"ÂfÇVTW'&÷"“ ¢v—B6ÆÆ&6²æç7vW"‚¢&WGW&à¢–b6ÆÆ&6²æg&öÕ÷W6W"æ–BÒF&vWC ¢v—B6ÆÆ&6²æç7vW"†“†âçB†ÆærÂ&æõö66W72"’Â6†÷uöÆW'CÕG'VR¢&WGW&à¢6æ6VÆÆVBÒF÷væÆöFW"æ6æ6VÅ÷W6W"‡F&vWB¢–b6æ6VÆÆVC ¢v—B6ÆÆ&6²æç7vW"†“†âçB†ÆærÂ&6æ6VÆÆVB"’¢VÇ6S ¢v—B6ÆÆ&6²æç7vW"†“†âçB†ÆærÂ&æõö7F—fUöF÷væÆöG2"’