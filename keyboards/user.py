from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from utils import i18n
from utils.i18n import quality_name

# Цвета кнопок Telegram: синий — главные действия, зелёный — выбор и поддержка, красный — отмена и закрытие.
Btn = tuple[str, str] | tuple[str, str, str]


def _rows(rows: list[list[Btn]]) -> InlineKeyboardMarkup:
    keyboard: list[list[InlineKeyboardButton]] = []
    for row in rows:
        kb_row: list[InlineKeyboardButton] = []
        for item in row:
            text, data = item[0], item[1]
            style = item[2] if len(item) > 2 else None
            kb_row.append(InlineKeyboardButton(text=text, callback_data=data, style=style))
        keyboard.append(kb_row)
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def main_menu(lang: str) -> InlineKeyboardMarkup:
    return _rows(
        [
            [(i18n.t(lang, "btn_video"), "m:video", "primary"), (i18n.t(lang, "btn_audio"), "m:audio", "primary")],
            [(i18n.t(lang, "btn_downloads"), "m:downloads"), (i18n.t(lang, "btn_settings"), "m:settings")],
            [(i18n.t(lang, "btn_help"), "m:help"), (i18n.t(lang, "btn_about"), "m:about")],
            [(i18n.t(lang, "btn_support"), "m:support", "success")],
        ]
    )


def back_to_menu(lang: str) -> InlineKeyboardMarkup:
    return _rows([[(i18n.t(lang, "btn_menu"), "m:menu")]])


def help_keyboard(lang: str) -> InlineKeyboardMarkup:
    return _rows(
        [
            [(i18n.t(lang, "btn_support"), "m:support", "success")],
            [(i18n.t(lang, "btn_menu"), "m:menu")],
        ]
    )


def support_keyboard(lang: str, url: str, show_button: bool = True, with_menu: bool = True) -> InlineKeyboardMarkup:
    rows: list[list[Btn]] = []
    if show_button and url:
        rows.append([(i18n.t(lang, "btn_support_contact"), f"url:{url}", "success")])
    if with_menu:
        rows.append([(i18n.t(lang, "btn_menu"), "m:menu")])
    return _url_keyboard(rows)


def subscription_keyboard(lang: str, channels: list[dict]) -> InlineKeyboardMarkup:
    rows: list[list[Btn]] = []
    for ch in channels:
        chat_id = str(ch.get("chat_id") or "")
        title = ch.get("title") or chat_id
        if chat_id.startswith("@") or chat_id.lstrip("-").isdigit():
            url = f"https://t.me/{chat_id.lstrip('@')}" if not chat_id.startswith("-") else None
            if url:
                rows.append([(f"📢 {title}", f"url:{url}")])
    rows.append([(i18n.t(lang, "btn_check_sub"), "sub:check", "success")])
    rows.append([(i18n.t(lang, "btn_menu"), "m:menu")])
    return _rows(rows)


def _url_keyboard(rows: list[list[Btn]]) -> InlineKeyboardMarkup:
    keyboard: list[list[InlineKeyboardButton]] = []
    for row in rows:
        kb_row = []
        for item in row:
            text, data = item[0], item[1]
            style = item[2] if len(item) > 2 else None
            if data.startswith("url:"):
                kb_row.append(InlineKeyboardButton(text=text, url=data[4:], style=style))
            else:
                kb_row.append(InlineKeyboardButton(text=text, callback_data=data, style=style))
        keyboard.append(kb_row)
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def card_keyboard(lang: str, token: str, info, prefs) -> InlineKeyboardMarkup:
    """Кнопки только для реально доступных качеств + звук + авто."""
    rows: list[list[Btn]] = []
    if info.is_gallery:
        label = i18n.t(lang, "gallery_button", count=len(info.items))
        return _rows([[(label, f"q:{token}:best", "primary")], [(i18n.t(lang, "btn_close"), "x", "danger")]])
    if info.is_playlist:
        title = i18n.t(lang, "btn_video")
        return _rows(
            [
                [(f"📥 {title} ({i18n.quality_name(lang, 'auto')})", f"pl:{token}", "primary")],
                [(i18n.t(lang, "btn_close"), "x", "danger")],
            ]
        )

    best_btn: Btn | None = None
    other: list[Btn] = []
    for quality in info.qualities:
        label = quality_name(lang, quality)
        if quality == "best":
            best_btn = ("✨ " + label, f"q:{token}:{quality}", "primary")
        else:
            other.append((label, f"q:{token}:{quality}", "primary"))
    if best_btn:
        rows.append([best_btn])
    for i in range(0, len(other), 3):
        rows.append(other[i : i + 3])
    audio_btn: Btn = ("🎵 " + quality_name(lang, "audio"), f"q:{token}:audio", "primary")
    if info.has_video:
        rows.append([audio_btn, ("🤖 " + quality_name(lang, "auto"), f"q:{token}:auto", "primary")])
    else:
        rows.append([audio_btn])
    rows.append([(i18n.t(lang, "btn_close"), "x", "danger")])
    return _rows(rows)


def audio_keyboard(lang: str, token: str) -> InlineKeyboardMarkup:
    return _rows(
        [
            [
                (i18n.t(lang, "a_m4a"), f"qa:{token}:m4a", "primary"),
                (i18n.t(lang, "a_mp3"), f"qa:{token}:mp3", "primary"),
            ],
            [(i18n.t(lang, "btn_back"), f"q:{token}:back")],
        ]
    )


def progress_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="✖️ Отмена", callback_data=f"c:{user_id}", style="danger")]]
    )


def close_keyboard(lang: str) -> InlineKeyboardMarkup:
    return _rows([[(i18n.t(lang, "btn_close"), "x", "danger")]])


def settings_keyboard(lang: str, prefs) -> InlineKeyboardMarkup:
    q_label = quality_name(lang, prefs.pref_quality if prefs.pref_quality in ("auto", "best", "1080", "720", "480", "360") else "auto")
    fmt_name = {"mp4": i18n.t(lang, "fmt_mp4"), "mp3": i18n.t(lang, "fmt_mp3"), "m4a": i18n.t(lang, "fmt_m4a")}.get(
        prefs.pref_format, i18n.t(lang, "fmt_mp4")
    )
    notif = i18n.t(lang, "on" if prefs.notifications else "off")
    ru_btn: Btn = (
        (("✅ " if prefs.language == "ru" else "") + i18n.t(lang, "lang_ru"), "s:lang:ru", "success")
        if prefs.language == "ru"
        else (i18n.t(lang, "lang_ru"), "s:lang:ru")
    )
    en_btn: Btn = (
        (("✅ " if prefs.language == "en" else "") + i18n.t(lang, "lang_en"), "s:lang:en", "success")
        if prefs.language == "en"
        else (i18n.t(lang, "lang_en"), "s:lang:en")
    )
    return _rows(
        [
            [(i18n.t(lang, "settings_quality_btn", value=q_label), "s:quality")],
            [(i18n.t(lang, "settings_format_btn", value=fmt_name), "s:format")],
            [ru_btn, en_btn],
            [(i18n.t(lang, "settings_notif_btn", value=notif), "s:notif")],
            [(i18n.t(lang, "btn_menu"), "m:menu")],
        ]
    )


def settings_quality_keyboard(lang: str, prefs) -> InlineKeyboardMarkup:
    options = ("auto", "best", "1080", "720", "480", "360")
    buttons: list[Btn] = []
    for value in options:
        mark = "✅ " if prefs.pref_quality == value else ""
        if prefs.pref_quality == value:
            buttons.append((mark + quality_name(lang, value), f"s:quality:{value}", "success"))
        else:
            buttons.append((mark + quality_name(lang, value), f"s:quality:{value}"))
    rows = [buttons[i : i + 3] for i in range(0, len(buttons), 3)]
    rows.append([(i18n.t(lang, "btn_back"), "m:settings")])
    return _rows(rows)


def settings_format_keyboard(lang: str, prefs) -> InlineKeyboardMarkup:
    buttons: list[Btn] = []
    for value, key in (("mp4", "fmt_mp4"), ("mp3", "fmt_mp3"), ("m4a", "fmt_m4a")):
        mark = "✅ " if prefs.pref_format == value else ""
        if prefs.pref_format == value:
            buttons.append((mark + i18n.t(lang, key), f"s:format:{value}", "success"))
        else:
            buttons.append((mark + i18n.t(lang, key), f"s:format:{value}"))
    return _rows([[b] for b in buttons] + [[(i18n.t(lang, "btn_back"), "m:settings")]])


def downloads_keyboard(lang: str) -> InlineKeyboardMarkup:
    return _rows(
        [
            [(i18n.t(lang, "btn_refresh"), "dl:refresh", "success"), (i18n.t(lang, "btn_menu"), "m:menu")],
        ]
    )
