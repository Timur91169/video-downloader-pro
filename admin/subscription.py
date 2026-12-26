from __future__ import annotations

import contextlib

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from admin.guard import AdminFilter, require_cb, simple_keyboard
from database.repo import Repo
from services.permissions import AdminContext
from services.subscription import ChannelError, verify_channel
from workers.cleanup import check_channels_once

router = Router(name="admin_subscription")


class SubStates(StatesGroup):
    add_channel = State()
    edit_text = State()


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    with contextlib.suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)


async def sub_view(repo: Repo) -> tuple[str, InlineKeyboardMarkup]:
    enabled = await repo.get_bool_setting("subscription_enabled", False)
    channels = await repo.list_channels()
    text = await repo.get_setting("subscription_text", "") or ""
    lines = [
        "📢 <b>Обязательная подписка</b>",
        "",
        f"Проверка: {'✅ включена' if enabled else '⏸ выключена'}",
        "",
    ]
    if channels:
        lines.append("Каналы:")
        for ch in channels:
            lines.append(f"• {ch.get('title') or ch['chat_id']} (<code>{ch['chat_id']}</code>)")
    else:
        lines.append("Каналов пока нет.")
    lines.append("")
    lines.append(f"Текст для пользователя: {text[:200] if text else 'не задан'}")
    rows: list[list[tuple[str, str]]] = [
        [("⏸ Выключить проверку" if enabled else "✅ Включить проверку", "adm:sub:toggle", "success")],
        [("➕ Добавить канал", "adm:sub:add", "primary")],
        [("✏️ Изменить текст", "adm:sub:text", "primary")],
        [("🔄 Проверить каналы", "adm:sub:check", "success")],
    ]
    for ch in channels:
        rows.append([(f"🗑 Удалить: {ch.get('title') or ch['chat_id']}", f"adm:sub:del:{ch['id']}", "danger")])
    rows.append([("⬅️ В панель", "adm:home")])
    return "\n".join(lines), simple_keyboard(rows)


@router.callback_query(F.data == "adm:sub", AdminFilter())
async def cb_sub(callback: CallbackQuery, admin: AdminContext, repo: Repo) -> None:
    if not await require_cb(callback, admin, "subscription"):
        return
    await callback.answer()
    text, markup = await sub_view(repo)
    await edit(callback, text, markup)


@router.callback_query(F.data == "adm:sub:toggle", AdminFilter())
async def cb_sub_toggle(callback: CallbackQuery, admin: AdminContext, repo: Repo) -> None:
    if not await require_cb(callback, admin, "subscription"):
        return
    current = await repo.get_bool_setting("subscription_enabled", False)
    if not current and not await repo.list_channels():
        await callback.answer("Сначала добавь хотя бы один канал.", show_alert=True)
        return
    await repo.set_setting("subscription_enabled", not current)
    await repo.add_event(admin.user_id, "subscription", f"проверка подписки: {'выкл' if current else 'вкл'}")
    await callback.answer("Сохранено")
    text, markup = await sub_view(repo)
    await edit(callback, text, markup)


@router.callback_query(F.data == "adm:sub:add", AdminFilter())
async def cb_sub_add(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "subscription"):
        return
    await callback.answer()
    await state.set_state(SubStates.add_channel)
    await edit(
        callback,
        "➕ Пришли канал: @username, ссылку t.me/… или ID вида -100…\n\n"
        "⚠️ Бот должен быть администратором канала — иначе он не сможет проверить подписку.",
        simple_keyboard([[("✖️ Отмена", "adm:sub", "danger")]]),
    )


@router.message(SubStates.add_channel, AdminFilter())
async def on_sub_add(message: Message, admin: AdminContext, state: FSMContext, repo: Repo, bot) -> None:
    if not admin.can("subscription"):
        await state.clear()
        return
    raw = (message.text or "").strip()
    if not raw:
        return
    try:
        stored, title = await verify_channel(bot, raw)
    except ChannelError as exc:
        await message.answer(f"⚠️ {exc}\n\nПришли другой канал или нажми «Отмена».", reply_markup=simple_keyboard([[("✖️ Отмена", "adm:sub", "danger")]]))
        return
    await repo.add_channel(stored, title, admin.user_id)
    await repo.add_event(admin.user_id, "subscription", f"добавлен канал {stored} ({title})")
    await state.clear()
    await message.answer(f"✅ Канал «{title}» добавлен и бот в нём администратор.")
    text, markup = await sub_view(repo)
    await message.answer(text, reply_markup=markup, disable_web_page_preview=True)


@router.callback_query(F.data.startswith("adm:sub:del:"), AdminFilter())
async def cb_sub_del(callback: CallbackQuery, admin: AdminContext, repo: Repo) -> None:
    if not await require_cb(callback, admin, "subscription"):
        return
    try:
        cid = int((callback.data or "").split(":")[3])
    except (IndexError, ValueError):
        await callback.answer()
        return
    channel = await repo.get_channel(cid)
    if channel is not None:
        await repo.remove_channel(cid)
        await repo.add_event(admin.user_id, "subscription", f"удалён канал {channel['chat_id']}")
        if not await repo.list_channels():
            await repo.set_setting("subscription_enabled", False)
    await callback.answer("Канал удалён")
    text, markup = await sub_view(repo)
    await edit(callback, text, markup)


@router.callback_query(F.data == "adm:sub:text", AdminFilter())
async def cb_sub_text(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "subscription"):
        return
    await callback.answer()
    await state.set_state(SubStates.edit_text)
    await edit(
        callback,
        "✏️ Пришли текст, который увидят пользователи под списком каналов (до 500 символов).\n"
        "Пришли «-», чтобы очистить.",
        simple_keyboard([[("✖️ Отмена", "adm:sub", "danger")]]),
    )


@router.message(SubStates.edit_text, AdminFilter())
async def on_sub_text(message: Message, admin: AdminContext, state: FSMContext, repo: Repo) -> None:
    if not admin.can("subscription"):
        await state.clear()
        return
    raw = (message.text or "").strip()
    if len(raw) > 500:
        await message.answer("⚠️ Слишком длинно (до 500 символов). Попробуй ещё раз или нажми «Отмена».")
        return
    value = "" if raw == "-" else raw
    await repo.set_setting("subscription_text", value)
    await repo.add_event(admin.user_id, "subscription", "изменён текст подписки")
    await state.clear()
    await message.answer("✅ Текст сохранён.")
    text, markup = await sub_view(repo)
    await message.answer(text, reply_markup=markup, disable_web_page_preview=True)


@router.callback_query(F.data == "adm:sub:check", AdminFilter())
async def cb_sub_check(callback: CallbackQuery, admin: AdminContext, repo: Repo, bot) -> None:
    if not await require_cb(callback, admin, "subscription"):
        return
    await callback.answer("Проверяю каналы…")
    channels = await repo.list_channels()
    if not channels:
        result = "Каналов нет — проверять нечего."
    else:
        problems = await check_channels_once(bot, repo, None)
        if problems:
            result = "⚠️ <b>Проблемы с каналами</b>\n\n" + "\n".join(f"• {p}" for p in problems)
        else:
            result = f"✅ Все каналы в порядке ({len(channels)}), бот — администратор в каждом."
    text, markup = await sub_view(repo)
    await edit(callback, result + "\n\n" + text, markup)
