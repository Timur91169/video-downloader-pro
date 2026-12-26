from __future__ import annotations

import contextlib
import html
import io

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from admin.guard import AdminFilter, simple_keyboard
from config import Settings
from database.repo import Repo
from services.cookies import (
    MAX_COOKIES_BYTES,
    CookiesFormatError,
    cookies_status,
    remove_cookies,
    save_cookies,
    validate_netscape_cookies,
)
from services.limits import format_local_time
from services.permissions import AdminContext
from utils.formatting import human_size

router = Router(name="admin_cookies")

TEXT_OWNER_ONLY = "⛔ Раздел YouTube / cookies доступен только владельцу."


class CookiesStates(StatesGroup):
    upload = State()


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    with contextlib.suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)


async def cookies_view(settings: Settings) -> tuple[str, InlineKeyboardMarkup]:
    path = settings.ytdlp_cookies_file
    status = cookies_status(path)
    lines = [
        "📺 <b>YouTube / cookies</b>",
        "",
        f"Файл: <code>{html.escape(str(path))}</code>",
    ]
    if status.exists:
        modified = format_local_time(status.modified_at.isoformat(), settings.timezone) if status.modified_at else "—"
        lines.append("Статус: ✅ файл есть")
        lines.append(f"Изменён: {modified}")
        lines.append(f"Строк: {status.lines} · размер: {human_size(status.size)}")
    else:
        lines.append("Статус: ⏸ файла нет — yt-dlp работает без cookies")
    lines += [
        "",
        "Cookies помогают, когда YouTube просит вход с сервера.",
        "Файл читается на каждый запрос: после загрузки или удаления перезапуск не нужен.",
        "⚠️ Это личные данные аккаунта. Не передавай файл другим людям.",
    ]
    rows: list[list[tuple[str, str]]] = [[("📤 Загрузить cookies.txt", "adm:cookies:upload", "primary")]]
    if status.exists:
        rows.append([("🗑 Удалить cookies", "adm:cookies:del", "danger")])
    rows.append([("⬅️ В панель", "adm:home")])
    return "\n".join(lines), simple_keyboard(rows)


@router.callback_query(F.data == "adm:cookies", AdminFilter())
async def cb_cookies(callback: CallbackQuery, admin: AdminContext, settings: Settings) -> None:
    if not admin.is_owner:
        await callback.answer(TEXT_OWNER_ONLY, show_alert=True)
        return
    await callback.answer()
    text, markup = await cookies_view(settings)
    await edit(callback, text, markup)


@router.callback_query(F.data == "adm:cookies:upload", AdminFilter())
async def cb_cookies_upload(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not admin.is_owner:
        await callback.answer(TEXT_OWNER_ONLY, show_alert=True)
        return
    await callback.answer()
    await state.set_state(CookiesStates.upload)
    await edit(
        callback,
        "📤 Пришли файл <code>cookies.txt</code> документом (до 1 МБ).\n\n"
        "Нужен формат Netscape HTTP Cookie File — так сохраняют расширения браузера.\n"
        "Пришли «Отмена», если передумал.",
        simple_keyboard([[("✖️ Отмена", "adm:cookies", "danger")]]),
    )


@router.message(CookiesStates.upload, AdminFilter())
async def on_cookies_upload(
    message: Message,
    admin: AdminContext,
    state: FSMContext,
    repo: Repo,
    settings: Settings,
    bot,
) -> None:
    if not admin.is_owner:
        await state.clear()
        return
    if (message.text or "").strip().lower() in {"отмена", "cancel", "/cancel"}:
        await state.clear()
        await message.answer("Загрузка cookies отменена.")
        text, markup = await cookies_view(settings)
        await message.answer(text, reply_markup=markup, disable_web_page_preview=True)
        return
    document = message.document
    if document is None:
        await message.answer(
            "⚠️ Нужен именно документ <code>cookies.txt</code>. Пришли файл документом.",
            reply_markup=simple_keyboard([[("✖️ Отмена", "adm:cookies", "danger")]]),
        )
        return
    name = (document.file_name or "").lower()
    if not name.endswith(".txt"):
        await message.answer(
            "⚠️ Нужен файл с расширением .txt (например <code>cookies.txt</code>).",
            reply_markup=simple_keyboard([[("✖️ Отмена", "adm:cookies", "danger")]]),
        )
        return
    if document.file_size is not None and document.file_size > MAX_COOKIES_BYTES:
        await message.answer(
            "⚠️ Файл больше 1 МБ. Экспортируй cookies ещё раз и пришли файл поменьше.",
            reply_markup=simple_keyboard([[("✖️ Отмена", "adm:cookies", "danger")]]),
        )
        return
    buffer = io.BytesIO()
    try:
        await bot.download(document, destination=buffer)
    except TelegramAPIError:
        await message.answer(
            "⚠️ Не удалось скачать файл из Telegram. Попробуй ещё раз.",
            reply_markup=simple_keyboard([[("✖️ Отмена", "adm:cookies", "danger")]]),
        )
        return
    data = buffer.getvalue()
    try:
        count = validate_netscape_cookies(data)
    except CookiesFormatError as exc:
        await message.answer(
            f"⚠️ Файл не подходит: {html.escape(str(exc))}\n\n"
            "Нужен формат Netscape HTTP Cookie File (7 полей через табуляцию). "
            "Экспортируй cookies заново и пришли другой файл.",
            reply_markup=simple_keyboard([[("✖️ Отмена", "adm:cookies", "danger")]]),
        )
        return
    save_cookies(settings.ytdlp_cookies_file, data)
    await state.clear()
    await repo.add_event(admin.user_id, "cookies", f"загружены cookies: {count} шт., {len(data)} байт")
    await message.answer(f"✅ Cookies сохранены ({count} шт.). Перезапуск не нужен: бот уже их использует.")
    text, markup = await cookies_view(settings)
    await message.answer(text, reply_markup=markup, disable_web_page_preview=True)


@router.callback_query(F.data == "adm:cookies:del", AdminFilter())
async def cb_cookies_del(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not admin.is_owner:
        await callback.answer(TEXT_OWNER_ONLY, show_alert=True)
        return
    removed = remove_cookies(settings.ytdlp_cookies_file)
    if removed:
        await repo.add_event(admin.user_id, "cookies", "удалены cookies")
    await callback.answer("Cookies удалены" if removed else "Файла уже нет")
    text, markup = await cookies_view(settings)
    await edit(callback, text, markup)
