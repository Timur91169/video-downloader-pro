from __future__ import annotations

import contextlib

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from admin.guard import AdminFilter, require_cb, simple_keyboard
from config import Settings
from database.repo import Repo
from services.permissions import AdminContext

router = Router(name="admin_users")
PAGE_SIZE = 8


class UserSearchStates(StatesGroup):
    query = State()


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    with contextlib.suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)


@router.callback_query(F.data.startswith("adm:users:"), AdminFilter())
async def cb_users(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "users"):
        return
    try:
        page = max(0, int((callback.data or "").split(":")[2]))
    except (IndexError, ValueError):
        page = 0
    total = await repo.count_users()
    users = await repo.list_users(limit=PAGE_SIZE, offset=page * PAGE_SIZE)
    await callback.answer()
    lines = [f"👥 <b>Пользователи</b> (всего {total})", ""]
    rows: list[list[tuple[str, str]]] = []
    for user in users:
        name = user.get("first_name") or "—"
        username = f"@{user['username']}" if user.get("username") else "без username"
        mark = "🚫 " if user.get("is_banned") else ""
        lines.append(
            f"{mark}<b>{name}</b> · {username} · <code>{user['user_id']}</code> · загрузок: {user.get('done_count', 0)}"
        )
        rows.append([(f"{'🚫 ' if user.get('is_banned') else '👤 '}{name} ({user['user_id']})", f"adm:user:{user['user_id']}")])
    if not users:
        lines.append("Пользователей пока нет.")
    nav: list[tuple[str, str]] = []
    if page > 0:
        nav.append(("⬅️ Назад", f"adm:users:{page - 1}"))
    if (page + 1) * PAGE_SIZE < total:
        nav.append(("Вперёд ➡️", f"adm:users:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([("🔍 Найти по ID или username", "adm:users:search", "primary")])
    rows.append([("⬅️ В панель", "adm:home")])
    await edit(callback, "\n".join(lines), simple_keyboard(rows))


@router.callback_query(F.data == "adm:users:search", AdminFilter())
async def cb_users_search(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "users"):
        return
    await callback.answer()
    await state.set_state(UserSearchStates.query)
    await edit(
        callback,
        "🔍 Пришли Telegram ID, @username или имя пользователя.",
        simple_keyboard([[("✖️ Отмена", "adm:users:0", "danger")]]),
    )


@router.message(UserSearchStates.query, AdminFilter())
async def on_users_search(message: Message, admin: AdminContext, state: FSMContext, repo: Repo) -> None:
    if not admin.can("users"):
        await state.clear()
        return
    query = (message.text or "").strip()
    await state.clear()
    user = await repo.find_user(query)
    if user is None:
        await message.answer("Пользователь не найден.", reply_markup=simple_keyboard([[("⬅️ К списку", "adm:users:0")]]))
        return
    await _send_user_card(message, repo, user, 0)


async def _send_user_card(target: Message, repo: Repo, user: dict, page: int = 0) -> None:
    text = await _user_card_text(repo, user)
    markup = _user_card_keyboard(user, page)
    await target.answer(text, reply_markup=markup)


async def _user_card_text(repo: Repo, user: dict) -> str:
    uid = int(user["user_id"])
    prefs = await repo.get_prefs(uid)
    adm = await repo.get_admin(uid)
    lines = [
        f"👤 <b>Пользователь</b> <code>{uid}</code>",
        "",
        f"• Username: {'@' + user['username'] if user.get('username') else 'нет'}",
        f"• Имя: {user.get('first_name') or '—'}",
        f"• Регистрация: {str(user.get('created_at') or '—')[:16].replace('T', ' ')}",
        f"• Последний раз: {str(user.get('last_seen_at') or '—')[:16].replace('T', ' ')}",
        f"• Успешных загрузок: {user.get('done_count', 0)}",
        f"• Статус: {'🚫 заблокирован' if user.get('is_banned') else '✅ активен'}",
        f"• Язык: {prefs.language} · качество: {prefs.pref_quality} · формат: {prefs.pref_format}",
    ]
    if adm:
        lines.append("• 🛡 Администратор")
    return "\n".join(lines)


def _user_card_keyboard(user: dict, page: int = 0) -> InlineKeyboardMarkup:
    uid = int(user["user_id"])
    rows: list[list[tuple[str, str]]] = []
    if user.get("is_banned"):
        rows.append([("✅ Разблокировать", f"adm:unban:{uid}", "success")])
    else:
        rows.append([("🚫 Заблокировать", f"adm:ban:{uid}", "danger")])
    rows.append([("⬅️ К списку", "adm:users:0")])
    return simple_keyboard(rows)


@router.callback_query(F.data.startswith("adm:user:"), AdminFilter())
async def cb_user(callback: CallbackQuery, admin: AdminContext, repo: Repo) -> None:
    if not await require_cb(callback, admin, "users"):
        return
    try:
        uid = int((callback.data or "").split(":")[2])
    except (IndexError, ValueError):
        await callback.answer()
        return
    user = await repo.get_user(uid)
    await callback.answer()
    if user is None:
        await edit(callback, "Пользователь не найден.", simple_keyboard([[("⬅️ К списку", "adm:users:0")]]))
        return
    await edit(callback, await _user_card_text(repo, user), _user_card_keyboard(user))


async def _protected(repo: Repo, settings: Settings, uid: int) -> str | None:
    if uid == settings.owner_id:
        return "Нельзя забанить владельца."
    if await repo.get_admin(uid) is not None:
        return "Нельзя забанить администратора. Сначала сними его права."
    return None


@router.callback_query(F.data.startswith("adm:ban:"), AdminFilter())
async def cb_ban(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "users"):
        return
    try:
        uid = int((callback.data or "").split(":")[2])
    except (IndexError, ValueError):
        await callback.answer()
        return
    reason = await _protected(repo, settings, uid)
    if reason:
        await callback.answer(reason, show_alert=True)
        return
    await repo.ban(uid, "", admin.user_id)
    await repo.add_event(admin.user_id, "users", f"заблокирован пользователь {uid}")
    await callback.answer("Пользователь заблокирован")
    user = await repo.get_user(uid)
    if user:
        await edit(callback, await _user_card_text(repo, user), _user_card_keyboard(user))


@router.callback_query(F.data.startswith("adm:unban:"), AdminFilter())
async def cb_unban(callback: CallbackQuery, admin: AdminContext, repo: Repo) -> None:
    if not await require_cb(callback, admin, "users"):
        return
    try:
        uid = int((callback.data or "").split(":")[2])
    except (IndexError, ValueError):
        await callback.answer()
        return
    await repo.unban(uid)
    await repo.add_event(admin.user_id, "users", f"разблокирован пользователь {uid}")
    await callback.answer("Пользователь разблокирован")
    user = await repo.get_user(uid)
    if user:
        await edit(callback, await _user_card_text(repo, user), _user_card_keyboard(user))
