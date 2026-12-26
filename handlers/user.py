from __future__ import annotations

import contextlib
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from config import Settings
from database.repo import Repo
from keyboards.user import (
    back_to_menu,
    downloads_keyboard,
    help_keyboard,
    main_menu,
    settings_format_keyboard,
    settings_keyboard,
    settings_quality_keyboard,
    support_keyboard,
)
from services.limits import format_local_time
from services.permissions import AdminContext
from services.subscription import missing_channels
from services.support import get_support
from utils import i18n
from utils.i18n import quality_name

log = logging.getLogger(__name__)

router = Router(name="user")

ALLOWED_PREF_QUALITIES = {"auto", "best", "1080", "720", "480", "360"}
ALLOWED_PREF_FORMATS = {"mp4", "mp3", "m4a"}


async def safe_edit(message: Message, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    try:
        await message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            log.debug("не удалось изменить сообщение: %s", exc)
    except TelegramAPIError as exc:
        log.debug("не удалось изменить сообщение: %s", exc)


def welcome_text(welcome_custom: str | None, lang: str) -> str:
    if lang == "en":
        return i18n.DEFAULT_WELCOME_EN
    return (welcome_custom or "").strip() or i18n.DEFAULT_WELCOME_RU


def about_text(about_custom: str | None, lang: str) -> str:
    custom = (about_custom or "").strip()
    if custom:
        return custom
    return i18n.t(lang, "about_text")


async def send_welcome(message: Message, repo: Repo, bot, settings: Settings, lang: str) -> None:
    custom = await repo.get_setting("welcome_text")
    await message.answer(welcome_text(custom, lang))
    await message.answer(i18n.t(lang, "menu_title"), reply_markup=main_menu(lang))
    if await repo.get_bool_setting("subscription_enabled", False):
        channels = await repo.list_channels()
        if channels and await missing_channels(bot, message.from_user.id, channels):
            from middleware.user import _deny_subscription

            await _deny_subscription(message, repo, lang, channels)


@router.message(CommandStart())
async def cmd_start(message: Message, repo: Repo, settings: Settings, bot, lang: str) -> None:
    await send_welcome(message, repo, bot, settings, lang)


@router.message(Command("help"))
async def cmd_help(message: Message, repo: Repo, settings: Settings, lang: str) -> None:
    daily = await repo.get_int_setting("daily_limit", settings.daily_limit)
    max_mb = await repo.get_int_setting("max_file_size_mb", settings.max_file_size_mb)
    daily_text = i18n.t(lang, "help_no_limit") if daily <= 0 else i18n.t(lang, "help_daily", daily_limit=daily)
    await message.answer(
        i18n.t(lang, "help_text", max_size_mb=max_mb, daily_text=daily_text),
        reply_markup=help_keyboard(lang),
    )


@router.message(Command("support"))
async def cmd_support(message: Message, repo: Repo, lang: str) -> None:
    info = await get_support(repo, lang)
    await message.answer(
        info.text,
        reply_markup=support_keyboard(lang, info.url, info.show_button),
        disable_web_page_preview=True,
    )


@router.message(Command("about"))
async def cmd_about(message: Message, repo: Repo, lang: str) -> None:
    custom = await repo.get_setting("about_text")
    await message.answer(about_text(custom, lang), reply_markup=back_to_menu(lang))


@router.message(Command("menu"))
async def cmd_menu(message: Message, lang: str) -> None:
    await message.answer(i18n.t(lang, "menu_title"), reply_markup=main_menu(lang))


@router.message(Command("stats"))
async def cmd_stats(message: Message, repo: Repo, settings: Settings, lang: str, admin: AdminContext | None) -> None:
    if admin is None or not admin.can("stats"):
        await message.answer(i18n.t(lang, "stats_denied"))
        return
    from services.stats import collect_stats
    from utils.formatting import human_size

    data = await collect_stats(repo, settings.temp_dir)
    lines = [
        i18n.t(lang, "stats_header"),
        f"👥 Пользователей: {data['users_total']}",
        f"🆕 За сутки: {data['users_today']} · за неделю: {data['users_week']}",
        f"⬇️ Загрузок: {data['downloads_total']} (✅ {data['downloads_done']} / ❌ {data['downloads_failed']})",
    ]
    if data["memory"] is not None:
        mem = data["memory"]
        lines.append(f"🧠 RAM: свободно {human_size(mem.available)} из {human_size(mem.total)}")
    if data["disk"] is not None:
        total, used, free = data["disk"]
        lines.append(f"💽 Диск: свободно {human_size(free)} из {human_size(total)}")
    await message.answer("\n".join(lines))


async def _settings_view(repo: Repo, user_id: int, lang: str) -> tuple[str, object]:
    prefs = await repo.get_prefs(user_id)
    text = (
        i18n.t(lang, "settings_title")
        + "\n\n"
        + "\n".join(
            [
                "• " + i18n.t(lang, "settings_quality", value=quality_name(lang, prefs.pref_quality)),
                "• " + i18n.t(lang, "settings_format", value=i18n.t(lang, {"mp4": "fmt_mp4", "mp3": "fmt_mp3", "m4a": "fmt_m4a"}.get(prefs.pref_format, "fmt_mp4"))),
                "• " + i18n.t(lang, "settings_language", value=i18n.t(lang, "lang_en" if prefs.language == "en" else "lang_ru")),
                "• " + i18n.t(lang, "settings_notifications", value=i18n.t(lang, "on" if prefs.notifications else "off")),
            ]
        )
    )
    return text, prefs


async def _downloads_text(
    repo: Repo, settings: Settings, user_id: int, lang: str, *, rows: list[dict] | None = None
) -> str:
    if rows is None:
        rows = await repo.user_downloads(user_id, limit=10)
    if not rows:
        return i18n.t(lang, "downloads_empty")
    from utils.formatting import human_size

    lines = [i18n.t(lang, "downloads_title", count=len(rows))]
    for num, row in enumerate(rows, start=1):
        status = i18n.t(lang, f"st_{row.get('status') or 'failed'}")
        quality = row.get("quality") or "?"
        if row.get("kind") == "audio":
            quality = str(quality).upper()
        lines.append(
            i18n.t(
                lang,
                "downloads_row",
                num=num,
                status=status,
                title=row.get("title") or "—",
                quality=quality,
                size=human_size(row.get("file_size")),
                date=format_local_time(row.get("created_at"), settings.timezone),
            )
        )
    return "\n".join(lines)


@router.callback_query(F.data == "m:menu")
async def cb_menu(callback: CallbackQuery, lang: str) -> None:
    await callback.answer()
    await safe_edit(callback.message, i18n.t(lang, "menu_title"), main_menu(lang))


@router.callback_query(F.data == "m:video")
async def cb_video(callback: CallbackQuery, lang: str) -> None:
    await callback.answer()
    await safe_edit(callback.message, i18n.t(lang, "video_prompt"), back_to_menu(lang))


@router.callback_query(F.data == "m:audio")
async def cb_audio(callback: CallbackQuery, lang: str) -> None:
    await callback.answer()
    await safe_edit(callback.message, i18n.t(lang, "audio_prompt"), back_to_menu(lang))


@router.callback_query(F.data == "m:help")
async def cb_help(callback: CallbackQuery, repo: Repo, settings: Settings, lang: str) -> None:
    await callback.answer()
    daily = await repo.get_int_setting("daily_limit", settings.daily_limit)
    max_mb = await repo.get_int_setting("max_file_size_mb", settings.max_file_size_mb)
    daily_text = i18n.t(lang, "help_no_limit") if daily <= 0 else i18n.t(lang, "help_daily", daily_limit=daily)
    text = i18n.t(lang, "help_text", max_size_mb=max_mb, daily_text=daily_text)
    await safe_edit(callback.message, text, help_keyboard(lang))


@router.callback_query(F.data == "m:support")
async def cb_support(callback: CallbackQuery, repo: Repo, lang: str) -> None:
    await callback.answer()
    info = await get_support(repo, lang)
    await safe_edit(
        callback.message,
        info.text,
        support_keyboard(lang, info.url, info.show_button),
    )


@router.callback_query(F.data == "m:about")
async def cb_about(callback: CallbackQuery, repo: Repo, lang: str) -> None:
    await callback.answer()
    custom = await repo.get_setting("about_text")
    await safe_edit(callback.message, about_text(custom, lang), back_to_menu(lang))


@router.callback_query(F.data.in_({"m:downloads", "dl:refresh"}))
async def cb_downloads(callback: CallbackQuery, repo: Repo, settings: Settings, lang: str) -> None:
    await callback.answer()
    rows = await repo.user_downloads(callback.from_user.id, limit=10)
    text = await _downloads_text(repo, settings, callback.from_user.id, lang, rows=rows)
    await safe_edit(callback.message, text, downloads_keyboard(lang, rows))


@router.callback_query(F.data.startswith("dld:"))
async def cb_download_remove(callback: CallbackQuery, repo: Repo, settings: Settings, lang: str) -> None:
    try:
        download_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer()
        return
    row = await repo.get_download(download_id, callback.from_user.id)
    if row is None:
        await callback.answer(i18n.t(lang, "downloads_not_found"), show_alert=True)
        return
    await repo.delete_download(download_id, callback.from_user.id)
    await callback.answer(i18n.t(lang, "downloads_removed"))
    rows = await repo.user_downloads(callback.from_user.id, limit=10)
    text = await _downloads_text(repo, settings, callback.from_user.id, lang, rows=rows)
    await safe_edit(callback.message, text, downloads_keyboard(lang, rows))


@router.callback_query(F.data == "m:settings")
async def cb_settings(callback: CallbackQuery, repo: Repo, lang: str) -> None:
    await callback.answer()
    text, prefs = await _settings_view(repo, callback.from_user.id, lang)
    await safe_edit(callback.message, text, settings_keyboard(lang, prefs))


@router.callback_query(F.data == "s:quality")
async def cb_settings_quality(callback: CallbackQuery, repo: Repo, lang: str) -> None:
    await callback.answer()
    prefs = await repo.get_prefs(callback.from_user.id)
    await safe_edit(callback.message, i18n.t(lang, "settings_title"), settings_quality_keyboard(lang, prefs))


@router.callback_query(F.data.startswith("s:quality:"))
async def cb_settings_quality_set(callback: CallbackQuery, repo: Repo, lang: str) -> None:
    value = (callback.data or "").split(":", 2)[2]
    if value not in ALLOWED_PREF_QUALITIES:
        await callback.answer(i18n.t(lang, "no_access"), show_alert=True)
        return
    await repo.set_user_field(callback.from_user.id, "pref_quality", value)
    await callback.answer(i18n.t(lang, "settings_saved"))
    text, prefs = await _settings_view(repo, callback.from_user.id, lang)
    await safe_edit(callback.message, text, settings_keyboard(lang, prefs))


@router.callback_query(F.data == "s:format")
async def cb_settings_format(callback: CallbackQuery, repo: Repo, lang: str) -> None:
    await callback.answer()
    prefs = await repo.get_prefs(callback.from_user.id)
    await safe_edit(callback.message, i18n.t(lang, "settings_title"), settings_format_keyboard(lang, prefs))


@router.callback_query(F.data.startswith("s:format:"))
async def cb_settings_format_set(callback: CallbackQuery, repo: Repo, lang: str) -> None:
    value = (callback.data or "").split(":", 2)[2]
    if value not in ALLOWED_PREF_FORMATS:
        await callback.answer(i18n.t(lang, "no_access"), show_alert=True)
        return
    await repo.set_user_field(callback.from_user.id, "pref_format", value)
    await callback.answer(i18n.t(lang, "settings_saved"))
    text, prefs = await _settings_view(repo, callback.from_user.id, lang)
    await safe_edit(callback.message, text, settings_keyboard(lang, prefs))


@router.callback_query(F.data.startswith("s:lang:"))
async def cb_settings_lang(callback: CallbackQuery, repo: Repo) -> None:
    value = (callback.data or "").split(":", 2)[2]
    if value not in i18n.SUPPORTED_LANGS:
        await callback.answer()
        return
    await repo.set_user_field(callback.from_user.id, "language", value)
    await callback.answer(i18n.t(value, "settings_saved"))
    text, prefs = await _settings_view(repo, callback.from_user.id, value)
    await safe_edit(callback.message, text, settings_keyboard(value, prefs))


@router.callback_query(F.data == "s:notif")
async def cb_settings_notif(callback: CallbackQuery, repo: Repo, lang: str) -> None:
    prefs = await repo.get_prefs(callback.from_user.id)
    await repo.set_user_field(callback.from_user.id, "notifications", not prefs.notifications)
    await callback.answer(i18n.t(lang, "settings_saved"))
    text, prefs = await _settings_view(repo, callback.from_user.id, lang)
    await safe_edit(callback.message, text, settings_keyboard(lang, prefs))


@router.callback_query(F.data == "sub:check")
async def cb_sub_check(callback: CallbackQuery, repo: Repo, bot, lang: str) -> None:
    if not await repo.get_bool_setting("subscription_enabled", False):
        await callback.answer(i18n.t(lang, "sub_disabled"), show_alert=True)
        return
    channels = await repo.list_channels()
    missing = await missing_channels(bot, callback.from_user.id, channels) if channels else []
    if missing:
        await callback.answer(i18n.t(lang, "sub_check_missing_cb"), show_alert=True)
        return
    await callback.answer(i18n.t(lang, "sub_check_ok_cb"), show_alert=True)
    await safe_edit(callback.message, i18n.t(lang, "sub_ok"), main_menu(lang))


@router.callback_query(F.data == "x")
async def cb_close(callback: CallbackQuery, lang: str) -> None:
    await callback.answer()
    with contextlib.suppress(TelegramAPIError):
        await callback.message.delete()
        return
    await safe_edit(callback.message, i18n.t(lang, "menu_title"), main_menu(lang))
