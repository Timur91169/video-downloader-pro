from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, Filter
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import Settings
from database.repo import Repo
from services.permissions import PERMISSIONS, AdminContext, resolve_admin

TEXT_ADMIN_ONLY = "⛔ Эта команда только для администрации."
TEXT_ADMIN_PRIVATE_ONLY = "Панель управления доступна только в личном чате с ботом."

# (право, callback, подпись)
PANEL_BUTTONS: tuple[tuple[str, str, str], ...] = (
    ("stats", "adm:stats", "📊 Статистика"),
    ("users", "adm:users:0", "👥 Пользователи"),
    ("subscription", "adm:sub", "📢 Подписка"),
    ("limits", "adm:limits", "⚙️ Лимиты"),
    ("security", "adm:security", "🛡 Защита"),
    ("broadcast", "adm:bc", "📨 Рассылки"),
    ("logs", "adm:logs", "📜 Журнал"),
    ("settings", "adm:opts", "🔧 Настройки"),
    ("support", "adm:support", "🆘 Поддержка"),
)


class AdminFilter(Filter):
    """Пропускает только администраторов и только в личном чате."""

    async def __call__(self, event, repo: Repo, settings: Settings) -> bool | dict:
        user = getattr(event, "from_user", None)
        if user is None:
            return False
        if isinstance(event, Message):
            if event.chat.type != "private":
                return False
        elif isinstance(event, CallbackQuery) and (
            event.message is None or getattr(event.message.chat, "type", None) != "private"
        ):
            return False
        ctx = await resolve_admin(repo, settings.owner_id, user.id)
        if ctx is None or not ctx.has_any():
            return False
        return {"admin": ctx}


async def require_cb(callback: CallbackQuery, admin: AdminContext | None, perm: str) -> bool:
    if admin is None or not admin.can(perm):
        await callback.answer("⛔ Нет доступа к этому разделу.", show_alert=True)
        return False
    return True


def panel_keyboard(admin: AdminContext) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for perm, data, label in PANEL_BUTTONS:
        if admin.can(perm):
            rows.append([InlineKeyboardButton(text=label, callback_data=data, style="primary")])
    if admin.is_owner:
        rows.append([InlineKeyboardButton(text="📺 YouTube / cookies", callback_data="adm:cookies", style="primary")])
        rows.append([InlineKeyboardButton(text="👑 Администраторы", callback_data="adm:admins", style="primary")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_button(data: str = "adm:home", label: str = "⬅️ В панель") -> InlineKeyboardButton:
    return InlineKeyboardButton(text=label, callback_data=data)


def simple_keyboard(rows: list[list[tuple[str, str] | tuple[str, str, str]]]) -> InlineKeyboardMarkup:
    keyboard: list[list[InlineKeyboardButton]] = []
    for row in rows:
        kb_row: list[InlineKeyboardButton] = []
        for item in row:
            text, data = item[0], item[1]
            style = item[2] if len(item) > 2 else None
            kb_row.append(InlineKeyboardButton(text=text, callback_data=data, style=style))
        keyboard.append(kb_row)
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def panel_text(admin: AdminContext) -> str:
    if admin.is_owner:
        role = "👑 Владелец"
    else:
        perms = ", ".join(PERMISSIONS[p] for p in PERMISSIONS if admin.can(p))
        role = f"🛡 Администратор\nПрава: {perms}"
    return f"🛠 <b>Панель управления</b>\n\n{role}\n\nВыбери раздел:"


def create_public_admin_router() -> Router:
    """Отвечает обычным пользователям на админские команды и кнопки."""
    router = Router(name="admin_public")

    @router.message(Command("admin", "stats", "ban", "unban"))
    async def on_admin_command(message: Message, repo: Repo, settings: Settings) -> None:
        user = message.from_user
        ctx = await resolve_admin(repo, settings.owner_id, user.id if user else None)
        if ctx is not None and ctx.has_any():
            await message.reply(TEXT_ADMIN_PRIVATE_ONLY)
        else:
            await message.reply(TEXT_ADMIN_ONLY)

    @router.callback_query(F.data.startswith("adm:"))
    async def on_admin_callback(callback: CallbackQuery, repo: Repo, settings: Settings) -> None:
        ctx = await resolve_admin(repo, settings.owner_id, callback.from_user.id)
        if ctx is not None and ctx.has_any():
            await callback.answer(TEXT_ADMIN_PRIVATE_ONLY, show_alert=True)
        else:
            await callback.answer("⛔ Нет доступа.", show_alert=True)

    return router
