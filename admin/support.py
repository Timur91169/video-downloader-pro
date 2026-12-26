from __future__ import annotations

import contextlib
import html

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from admin.guard import AdminFilter, require_cb, simple_keyboard
from config import Settings
from database.repo import Repo
from keyboards.user import support_keyboard
from services.permissions import AdminContext
from services.support import get_support
from utils import i18n
from utils.support import DEFAULT_CONTACT, normalize_contact

router = Router(name="admin_support")


class SupportStates(StatesGroup):
    edit_text = State()
    edit_contact = State()


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    with contextlib.suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)


async def support_view(repo: Repo) -> tuple[str, InlineKeyboardMarkup]:
    custom = (await repo.get_setting("support_text", "") or "").strip()
    default = i18n.t("ru", "support_default_text")
    shown = custom or default
    raw_contact = (await repo.get_setting("support_contact", DEFAULT_CONTACT) or "").strip()
    contact = normalize_contact(raw_contact) or DEFAULT_CONTACT
    info = await get_support(repo, "ru")
    lines = [
        "🆘 <b>Поддержка</b>",
        "",
        f"• Текст сообщения: {'свой' if custom else 'стандартный'}",
        f"<blockquote>{html.escape(shown[:400])}</blockquote>",
        f"• Контакт: <code>{html.escape(contact)}</code> → {html.escape(info.url)}",
        f"• Кнопка «{i18n.t('ru', 'btn_support_contact')}»: {'✅ вкл' if info.show_button else '⏸ выкл'}",
        "",
        "Пользователи видят это по команде /support и кнопке «Поддержка».",
    ]
    rows: list[list[tuple[str, str]]] = [
        [("✏️ Изменить текст", "adm:support:text", "primary")],
        [("📞 Изменить контакт", "adm:support:contact", "primary")],
        [(f"🔘 Кнопка: {'вкл' if info.show_button else 'выкл'}", "adm:support:toggle", "success")],
        [("📨 Отправить тест", "adm:support:test", "primary")],
        [("⬅️ В панель", "adm:home")],
    ]
    return "\n".join(lines), simple_keyboard(rows)


@router.callback_query(F.data == "adm:support", AdminFilter())
async def cb_support(callback: CallbackQuery, admin: AdminContext, repo: Repo) -> None:
    if not await require_cb(callback, admin, "support"):
        return
    await callback.answer()
    text, markup = await support_view(repo)
    await edit(callback, text, markup)


@router.callback_query(F.data == "adm:support:text", AdminFilter())
async def cb_support_text(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "support"):
        return
    await callback.answer()
    await state.set_state(SupportStates.edit_text)
    await edit(
        callback,
        "✏️ Пришли новый текст сообщения поддержки (до 1000 символов).\n\n"
        "Можно использовать HTML: <b>жирный</b>, <i>курсив</i>, ссылки.\n"
        "Пришли «-», чтобы вернуть стандартный текст.",
        simple_keyboard([[("✖️ Отмена", "adm:support", "danger")]]),
    )


@router.message(SupportStates.edit_text, AdminFilter())
async def on_support_text(message: Message, admin: AdminContext, state: FSMContext, repo: Repo) -> None:
    if not admin.can("support"):
        await state.clear()
        return
    raw = (message.text or "").strip()
    if not raw or len(raw) > 1000:
        await message.answer(
            "⚠️ Текст пустой или слишком длинный (до 1000 символов). Попробуй ещё раз или нажми «Отмена».",
            reply_markup=simple_keyboard([[("✖️ Отмена", "adm:support", "danger")]]),
        )
        return
    await state.clear()
    if raw == "-":
        await repo.set_setting("support_text", "")
        await repo.add_event(admin.user_id, "support", "сброшен текст поддержки")
        await message.answer("✅ Вернул стандартный текст поддержки.")
    else:
        await repo.set_setting("support_text", raw)
        await repo.add_event(admin.user_id, "support", "изменён текст поддержки")
        await message.answer("✅ Текст поддержки сохранён.")
    text, markup = await support_view(repo)
    await message.answer(text, reply_markup=markup, disable_web_page_preview=True)


@router.callback_query(F.data == "adm:support:contact", AdminFilter())
async def cb_support_contact(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "support"):
        return
    await callback.answer()
    await state.set_state(SupportStates.edit_contact)
    await edit(
        callback,
        "📞 Пришли новый контакт владельца:\n"
        "• username: <code>@LunarDance_35</code>\n"
        "• или ссылку: <code>https://t.me/LunarDance_35</code>\n\n"
        f"Пришли «-», чтобы вернуть {DEFAULT_CONTACT}.",
        simple_keyboard([[("✖️ Отмена", "adm:support", "danger")]]),
    )


@router.message(SupportStates.edit_contact, AdminFilter())
async def on_support_contact(message: Message, admin: AdminContext, state: FSMContext, repo: Repo) -> None:
    if not admin.can("support"):
        await state.clear()
        return
    raw = (message.text or "").strip()
    if raw == "-":
        await state.clear()
        await repo.set_setting("support_contact", DEFAULT_CONTACT)
        await repo.add_event(admin.user_id, "support", f"сброшен контакт поддержки: {DEFAULT_CONTACT}")
        await message.answer("✅ Вернул контакт по умолчанию.")
        text, markup = await support_view(repo)
        await message.answer(text, reply_markup=markup, disable_web_page_preview=True)
        return
    contact = normalize_contact(raw) if len(raw) <= 200 else None
    if contact is None:
        await message.answer(
            "⚠️ Неверный формат. Пришли username вида <code>@username</code> "
            "или ссылку вида <code>https://t.me/username</code>.",
            reply_markup=simple_keyboard([[("✖️ Отмена", "adm:support", "danger")]]),
        )
        return
    await state.clear()
    await repo.set_setting("support_contact", contact)
    await repo.add_event(admin.user_id, "support", f"изменён контакт поддержки: {contact}")
    await message.answer(f"✅ Контакт сохранён: <code>{html.escape(contact)}</code>")
    text, markup = await support_view(repo)
    await message.answer(text, reply_markup=markup, disable_web_page_preview=True)


@router.callback_query(F.data == "adm:support:toggle", AdminFilter())
async def cb_support_toggle(callback: CallbackQuery, admin: AdminContext, repo: Repo) -> None:
    if not await require_cb(callback, admin, "support"):
        return
    current = await repo.get_bool_setting("support_show_button", True)
    await repo.set_setting("support_show_button", not current)
    await repo.add_event(admin.user_id, "support", f"кнопка поддержки: {'выкл' if current else 'вкл'}")
    await callback.answer("Сохранено")
    text, markup = await support_view(repo)
    await edit(callback, text, markup)


@router.callback_query(F.data == "adm:support:test", AdminFilter())
async def cb_support_test(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings, bot) -> None:
    if not await require_cb(callback, admin, "support"):
        return
    info = await get_support(repo, "ru")
    try:
        await bot.send_message(
            settings.owner_id,
            info.text,
            reply_markup=support_keyboard("ru", info.url, info.show_button),
            disable_web_page_preview=True,
        )
    except TelegramAPIError:
        await callback.answer("⚠️ Не удалось отправить тест владельцу.", show_alert=True)
        return
    await callback.answer("Тест отправлен владельцу")
