from __future__ import annotations

import contextlib

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from admin.guard import AdminFilter, panel_keyboard, panel_text, require_cb, simple_keyboard
from config import Settings
from database.repo import Repo
from downloader import Downloader
from services.limits import format_local_time
from services.permissions import (
    PERMISSIONS,
    AdminContext,
    can_manage_admins,
    dump_permissions,
    parse_permissions,
)
from services.stats import collect_stats
from services.storage import directory_size
from services.updater import update_ytdlp
from utils.formatting import human_size

router = Router(name="admin_panel")


class PanelStates(StatesGroup):
    welcome = State()
    about = State()
    new_user_notify = State()
    add_admin = State()


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    with contextlib.suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)


@router.message(Command("admin"), AdminFilter())
async def cmd_admin(message: Message, admin: AdminContext) -> None:
    await message.answer(panel_text(admin), reply_markup=panel_keyboard(admin))


@router.message(Command("stats"), AdminFilter())
async def cmd_stats(message: Message, admin: AdminContext, repo: Repo, settings: Settings, downloader: Downloader) -> None:
    if not admin.can("stats"):
        await message.answer("⛔ Нет доступа к статистике.")
        return
    await message.answer(await stats_text(repo, settings, downloader), reply_markup=simple_keyboard([[("🔄 Обновить", "adm:stats", "success"), ("⬅️ В панель", "adm:home")]]))


@router.callback_query(F.data == "adm:home", AdminFilter())
async def cb_home(callback: CallbackQuery, admin: AdminContext) -> None:
    await callback.answer()
    await edit(callback, panel_text(admin), panel_keyboard(admin))


async def stats_text(repo: Repo, settings: Settings, downloader: Downloader) -> str:
    data = await collect_stats(repo, settings.temp_dir)
    lines = [
        "📊 <b>Статистика</b>",
        "",
        "👥 <b>Пользователи</b>",
        f"• Всего: {data['users_total']}",
        f"• Новых за сутки: {data['users_today']}",
        f"• Новых за неделю: {data['users_week']}",
        f"• Активных за неделю: {data['active_users_week']}",
        "",
        "⬇️ <b>Загрузки</b>",
        f"• Всего: {data['downloads_total']} (за сутки: {data['downloads_today']})",
        f"• Успешных: {data['downloads_done']}",
        f"• Неудачных: {data['downloads_failed']}",
        f"• Не влезли в лимит: {data['downloads_too_large']}",
        f"• Отменено: {data['downloads_cancelled']}",
        f"• Сейчас в работе: {downloader.active_count}",
        "",
        "🌐 <b>Популярные платформы</b>",
    ]
    lines.append("\n".join(f"• {name}: {cnt}" for name, cnt in data["top_platforms"]) or "• пока нет данных")
    lines.append("")
    lines.append("📁 <b>Популярные форматы</b>")
    lines.append("\n".join(f"• {name}: {cnt}" for name, cnt in data["top_formats"]) or "• пока нет данных")
    lines.append("")
    lines.append("🖥 <b>Сервер</b>")
    mem = data["memory"]
    if mem is not None:
        used = mem.total - mem.available
        lines.append(f"• RAM: {human_size(used)} из {human_size(mem.total)} (свободно {human_size(mem.available)})")
    else:
        lines.append("• RAM: нет данных /proc/meminfo")
    disk = data["disk"]
    if disk is not None:
        total, used_disk, free = disk
        lines.append(f"• Диск: занято {human_size(used_disk)} из {human_size(total)} (свободно {human_size(free)})")
    lines.append(f"• Папка temp: {human_size(directory_size(settings.temp_dir))}")
    if data["errors"]:
        lines.append("")
        lines.append("⚠️ <b>Последние ошибки</b>")
        for err in data["errors"]:
            lines.append(f"• {format_local_time(err['created_at'], settings.timezone)}: {str(err['message'])[:120]}")
    return "\n".join(lines)


@router.callback_query(F.data == "adm:stats", AdminFilter())
async def cb_stats(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings, downloader: Downloader) -> None:
    if not await require_cb(callback, admin, "stats"):
        return
    await callback.answer()
    await edit(callback, await stats_text(repo, settings, downloader), simple_keyboard([[("🔄 Обновить", "adm:stats", "success"), ("⬅️ В панель", "adm:home")]]))


@router.callback_query(F.data == "adm:logs", AdminFilter())
async def cb_logs(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "logs"):
        return
    await callback.answer()
    events = await repo.list_events(20)
    errors = await repo.list_errors(5)
    lines = ["📜 <b>Журнал событий</b>", ""]
    if events:
        for ev in events:
            stamp = format_local_time(ev["created_at"], settings.timezone)
            lines.append(f"• {stamp} [{ev['kind']}] {str(ev['message'])[:160]}")
    else:
        lines.append("Событий пока нет.")
    if errors:
        lines.append("")
        lines.append("⚠️ <b>Ошибки</b>")
        for err in errors:
            stamp = format_local_time(err["created_at"], settings.timezone)
            lines.append(f"• {stamp}: {str(err['message'])[:160]}")
    await edit(callback, "\n".join(lines), simple_keyboard([[("🔄 Обновить", "adm:logs", "success"), ("⬅️ В панель", "adm:home")]]))


# --- настройки бота ---


async def options_text(repo: Repo, settings: Settings) -> str:
    notify = await repo.get_bool_setting("notify_new_users", True)
    welcome = (await repo.get_setting("welcome_text") or "").strip()
    about = (await repo.get_setting("about_text") or "").strip()
    notify_text = (await repo.get_setting("new_user_notify_text") or "").strip()
    return (
        "🔧 <b>Настройки бота</b>\n\n"
        f"• Уведомления о новых пользователях: {'вкл' if notify else 'выкл'}\n"
        f"• Приветствие: {'своё' if welcome else 'стандартное'}\n"
        f"• О боте: {'своё' if about else 'стандартное'}\n"
        f"• Текст уведомления о новом пользователе: {'своё' if notify_text else 'стандартный'}\n"
        f"• Владелец: <code>{settings.owner_id}</code>\n\n"
        "Кнопки ниже меняют эти параметры."
    )


async def options_keyboard(repo: Repo, admin: AdminContext) -> InlineKeyboardMarkup:
    notify = await repo.get_bool_setting("notify_new_users", True)
    rows = [
        [("✏️ Изменить приветствие", "adm:opts:welcome", "primary")],
        [("✏️ Изменить «О боте»", "adm:opts:about", "primary")],
        [("✏️ Изменить уведомление о новом пользователе", "adm:opts:newuser", "primary")],
        [("🔄 Обновить yt-dlp", "adm:opts:ytdlp", "primary")],
        [(f"🔔 Уведомления о новых: {'вкл' if notify else 'выкл'}", "adm:opts:notify", "success")],
    ]
    if admin.is_owner:
        rows.append([("👑 Администраторы", "adm:admins", "primary")])
    rows.append([("⬅️ В панель", "adm:home")])
    return simple_keyboard(rows)


@router.callback_query(F.data == "adm:opts", AdminFilter())
async def cb_opts(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "settings"):
        return
    await callback.answer()
    await edit(callback, await options_text(repo, settings), await options_keyboard(repo, admin))


@router.callback_query(F.data == "adm:opts:notify", AdminFilter())
async def cb_opts_notify(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "settings"):
        return
    current = await repo.get_bool_setting("notify_new_users", True)
    await repo.set_setting("notify_new_users", not current)
    await repo.add_event(admin.user_id, "settings", f"уведомления о новых: {'выкл' if current else 'вкл'}")
    await callback.answer("Сохранено")
    await edit(callback, await options_text(repo, settings), await options_keyboard(repo, admin))


@router.callback_query(F.data == "adm:opts:ytdlp", AdminFilter())
async def cb_opts_ytdlp(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "settings"):
        return
    await callback.answer("Обновляю yt-dlp…")
    ok, result = await update_ytdlp()
    await repo.add_event(admin.user_id, "ytdlp", result)
    if not ok:
        await repo.add_error(admin.user_id, None, f"yt-dlp update: {result}")
    text = ("✅ " if ok else "⚠️ ") + result
    await edit(callback, text + "\n\n" + await options_text(repo, settings), await options_keyboard(repo, admin))


@router.callback_query(F.data == "adm:opts:welcome", AdminFilter())
async def cb_opts_welcome(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "settings"):
        return
    await callback.answer()
    await state.set_state(PanelStates.welcome)
    await edit(
        callback,
        "✏️ Пришли новый текст приветствия для /start.\n\n"
        "Можно использовать HTML: <b>жирный</b>, <i>курсив</i>, ссылки.\n"
        "Пришли «-», чтобы вернуть стандартное приветствие.",
        simple_keyboard([[("✖️ Отмена", "adm:opts", "danger")]]),
    )


@router.message(PanelStates.welcome, AdminFilter())
async def on_welcome_text(message: Message, admin: AdminContext, state: FSMContext, repo: Repo, settings: Settings) -> None:
    if not admin.can("settings"):
        await state.clear()
        return
    text = (message.text or "").strip()
    await state.clear()
    if not text or len(text) > 3000:
        await message.answer("⚠️ Текст пустой или слишком длинный (до 3000 символов). Попробуй ещё раз через настройки.")
        return
    if text == "-":
        await repo.set_setting("welcome_text", "")
        await message.answer("✅ Вернул стандартное приветствие.")
    else:
        await repo.set_setting("welcome_text", text)
        await repo.add_event(admin.user_id, "settings", "изменено приветствие")
        await message.answer("✅ Приветствие сохранено. Проверь: /start")
    await message.answer(await options_text(repo, settings), reply_markup=await options_keyboard(repo, admin))


@router.callback_query(F.data == "adm:opts:about", AdminFilter())
async def cb_opts_about(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "settings"):
        return
    await callback.answer()
    await state.set_state(PanelStates.about)
    await edit(
        callback,
        "✏️ Пришли новый текст для раздела «О боте».\n\n"
        "Можно использовать HTML: <b>жирный</b>, <i>курсив</i>, ссылки.\n"
        "Пришли «-», чтобы вернуть стандартный текст.",
        simple_keyboard([[("✖️ Отмена", "adm:opts", "danger")]]),
    )


@router.message(PanelStates.about, AdminFilter())
async def on_about_text(message: Message, admin: AdminContext, state: FSMContext, repo: Repo, settings: Settings) -> None:
    if not admin.can("settings"):
        await state.clear()
        return
    text = (message.text or "").strip()
    await state.clear()
    if not text or len(text) > 3000:
        await message.answer("⚠️ Текст пустой или слишком длинный (до 3000 символов). Попробуй ещё раз через настройки.")
        return
    if text == "-":
        await repo.set_setting("about_text", "")
        await message.answer("✅ Вернул стандартный текст «О боте».")
    else:
        await repo.set_setting("about_text", text)
        await repo.add_event(admin.user_id, "settings", "изменён текст «О боте»")
        await message.answer("✅ Текст «О боте» сохранён. Проверь: /about")
    await message.answer(await options_text(repo, settings), reply_markup=await options_keyboard(repo, admin))


@router.callback_query(F.data == "adm:opts:newuser", AdminFilter())
async def cb_opts_newuser(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "settings"):
        return
    await callback.answer()
    await state.set_state(PanelStates.new_user_notify)
    await edit(
        callback,
        "✏️ Пришли свой текст уведомления о новом пользователе.\n\n"
        "Доступны подстановки: {user_id}, {username}, {first_name}, {created_at}, {total_users}.\n"
        "Можно использовать HTML. Пришли «-», чтобы вернуть стандартный текст.",
        simple_keyboard([[("✖️ Отмена", "adm:opts", "danger")]]),
    )


@router.message(PanelStates.new_user_notify, AdminFilter())
async def on_new_user_notify_text(message: Message, admin: AdminContext, state: FSMContext, repo: Repo, settings: Settings) -> None:
    if not admin.can("settings"):
        await state.clear()
        return
    text = (message.text or "").strip()
    await state.clear()
    if not text or len(text) > 3000:
        await message.answer("⚠️ Текст пустой или слишком длинный (до 3000 символов). Попробуй ещё раз через настройки.")
        return
    if text == "-":
        await repo.set_setting("new_user_notify_text", "")
        await message.answer("✅ Вернул стандартное уведомление о новом пользователе.")
    else:
        await repo.set_setting("new_user_notify_text", text)
        await repo.add_event(admin.user_id, "settings", "изменено уведомление о новом пользователе")
        await message.answer("✅ Уведомление сохранено.")
    await message.answer(await options_text(repo, settings), reply_markup=await options_keyboard(repo, admin))


# --- администраторы (только владелец) ---


def _admins_keyboard(admins: list[dict]) -> InlineKeyboardMarkup:
    rows: list[list[tuple[str, str]]] = []
    for item in admins:
        perms = parse_permissions(item.get("permissions"))
        rows.append([(f"⚙️ {item['user_id']} · прав: {len(perms)}", f"adm:admin:menu:{item['user_id']}")])
    rows.append([("➕ Добавить администратора", "adm:admin:add", "primary")])
    rows.append([("⬅️ В панель", "adm:home")])
    return simple_keyboard(rows)


async def _admins_view(repo: Repo, settings: Settings) -> tuple[str, InlineKeyboardMarkup]:
    admins = await repo.list_admins()
    lines = ["👑 <b>Администраторы</b>", "", f"Владелец: <code>{settings.owner_id}</code> (все права)", ""]
    if admins:
        for item in admins:
            perms = parse_permissions(item.get("permissions"))
            names = ", ".join(PERMISSIONS[p] for p in PERMISSIONS if p in perms) or "нет прав"
            lines.append(f"• <code>{item['user_id']}</code> — {names}")
    else:
        lines.append("Админов пока нет.")
    lines.append("")
    lines.append("Администратор видит только разделы, на которые у него есть права.")
    return "\n".join(lines), _admins_keyboard(admins)


@router.callback_query(F.data == "adm:admins", AdminFilter())
async def cb_admins(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not can_manage_admins(admin):
        await callback.answer("⛔ Только владелец управляет администраторами.", show_alert=True)
        return
    await callback.answer()
    text, keyboard = await _admins_view(repo, settings)
    await edit(callback, text, keyboard)


@router.callback_query(F.data == "adm:admin:add", AdminFilter())
async def cb_admin_add(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not can_manage_admins(admin):
        await callback.answer("⛔ Только владелец управляет администраторами.", show_alert=True)
        return
    await callback.answer()
    await state.set_state(PanelStates.add_admin)
    await edit(
        callback,
        "➕ Пришли Telegram ID нового администратора (число).\n\nОн должен хотя бы раз запустить бота (/start).",
        simple_keyboard([[("✖️ Отмена", "adm:admins", "danger")]]),
    )


@router.message(PanelStates.add_admin, AdminFilter())
async def on_admin_add(message: Message, admin: AdminContext, state: FSMContext, repo: Repo, settings: Settings, bot) -> None:
    if not can_manage_admins(admin):
        await state.clear()
        return
    raw = (message.text or "").strip()
    await state.clear()
    if not raw.lstrip("-").isdigit():
        await message.answer("⚠️ Нужен числовой Telegram ID. Попробуй снова через раздел «Администраторы».")
        return
    user_id = int(raw)
    if user_id == settings.owner_id:
        await message.answer("Это владелец, у него уже все права.")
        return
    user = await repo.get_user(user_id)
    if user is None:
        try:
            chat = await bot.get_chat(user_id)
            await repo.upsert_user(user_id, chat.username, chat.first_name, None)
        except Exception:  # noqa: BLE001
            await message.answer("⚠️ Не нашёл такого пользователя. Пусть он сначала нажмёт /start в боте.")
            return
    await repo.add_admin(user_id, dump_permissions(frozenset({"stats", "logs"})), admin.user_id)
    await repo.add_event(admin.user_id, "admins", f"назначен администратор {user_id}")
    text, keyboard = await _admins_view(repo, settings)
    await message.answer(
        f"✅ Пользователь <code>{user_id}</code> теперь администратор. Настрой его права:\n\n" + text,
        reply_markup=keyboard,
    )


async def _admin_edit_view(repo: Repo, uid: int) -> tuple[str, InlineKeyboardMarkup] | None:
    row = await repo.get_admin(uid)
    if row is None:
        return None
    perms = parse_permissions(row.get("permissions"))
    rows: list[list[tuple[str, str]]] = []
    for perm in PERMISSIONS:
        mark = "✅" if perm in perms else "⬜"
        if perm in perms:
            rows.append([(f"{mark} {PERMISSIONS[perm]}", f"adm:admin:perm:{uid}:{perm}", "success")])
        else:
            rows.append([(f"{mark} {PERMISSIONS[perm]}", f"adm:admin:perm:{uid}:{perm}")])
    rows.append([("🗑 Снять администратора", f"adm:admin:del:{uid}", "danger")])
    rows.append([("⬅️ К списку", "adm:admins")])
    text = f"⚙️ <b>Права администратора</b> <code>{uid}</code>\n\nНажимай на раздел, чтобы включить или выключить право."
    return text, simple_keyboard(rows)


@router.callback_query(F.data.startswith("adm:admin:menu:"), AdminFilter())
async def cb_admin_edit(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not can_manage_admins(admin):
        await callback.answer("⛔ Только владелец управляет администраторами.", show_alert=True)
        return
    try:
        uid = int((callback.data or "").split(":")[3])
    except (IndexError, ValueError):
        await callback.answer()
        return
    view = await _admin_edit_view(repo, uid)
    await callback.answer()
    if view is None:
        text, keyboard = await _admins_view(repo, settings)
        await edit(callback, text, keyboard)
        return
    await edit(callback, view[0], view[1])


@router.callback_query(F.data.startswith("adm:admin:perm:"), AdminFilter())
async def cb_admin_perm(callback: CallbackQuery, admin: AdminContext, repo: Repo) -> None:
    if not can_manage_admins(admin):
        await callback.answer("⛔ Только владелец управляет администраторами.", show_alert=True)
        return
    parts = (callback.data or "").split(":")
    try:
        uid = int(parts[3])
        perm = parts[4]
    except (IndexError, ValueError):
        await callback.answer()
        return
    if perm not in PERMISSIONS:
        await callback.answer()
        return
    row = await repo.get_admin(uid)
    if row is None:
        await callback.answer("Админ не найден", show_alert=True)
        return
    perms = set(parse_permissions(row.get("permissions")))
    if perm in perms:
        perms.discard(perm)
    else:
        perms.add(perm)
    if not perms:
        await callback.answer("Нужно оставить хотя бы одно право или снять администратора.", show_alert=True)
        return
    await repo.add_admin(uid, dump_permissions(frozenset(perms)), admin.user_id)
    await repo.add_event(admin.user_id, "admins", f"права {uid}: {dump_permissions(frozenset(perms))}")
    view = await _admin_edit_view(repo, uid)
    await callback.answer("Сохранено")
    if view:
        await edit(callback, view[0], view[1])


@router.callback_query(F.data.startswith("adm:admin:del:"), AdminFilter())
async def cb_admin_del(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not can_manage_admins(admin):
        await callback.answer("⛔ Только владелец управляет администраторами.", show_alert=True)
        return
    try:
        uid = int((callback.data or "").split(":")[3])
    except (IndexError, ValueError):
        await callback.answer()
        return
    await repo.remove_admin(uid)
    await repo.add_event(admin.user_id, "settings", f"снят администратор {uid}")
    await callback.answer("Администратор снят")
    text, keyboard = await _admins_view(repo, settings)
    await edit(callback, text, keyboard)
