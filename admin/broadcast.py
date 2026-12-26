from __future__ import annotations

import contextlib

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from admin.guard import AdminFilter, require_cb, simple_keyboard
from database.repo import Repo
from services.broadcast import (
    ALLOWED_TYPES,
    BroadcastManager,
    BroadcastPayload,
    send_payload,
)
from services.limits import format_local_time
from services.permissions import AdminContext

router = Router(name="admin_broadcast")

TYPE_LABELS: dict[str, str] = {
    "text": "📝 Текст",
    "photo": "🖼 Фото",
    "video": "🎬 Видео",
    "document": "📎 Документ",
    "audio": "🎵 Аудио",
    "voice": "🎤 Голосовое",
}

TYPE_PROMPTS: dict[str, str] = {
    "text": "Пришли текст рассылки. Можно использовать Telegram HTML: <b>жирный</b>, <i>курсив</i>, <a href=\"https://…\">ссылка</a>, <code>код</code>.",
    "photo": "Пришли фото. Подпись к фото — необязательно (можно с форматированием).",
    "video": "Пришли видео. Подпись к видео — необязательно.",
    "document": "Пришли документ. Подпись — необязательно.",
    "audio": "Пришли аудио. Подпись — необязательно.",
    "voice": "Пришли голосовое сообщение.",
}


class BroadcastStates(StatesGroup):
    content = State()
    button = State()


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    with contextlib.suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)


def _status_label(status: str) -> str:
    return {
        "draft": "черновик",
        "sending": "отправляется",
        "done": "отправлена",
        "cancelled": "остановлена",
    }.get(status, status)


async def menu_view(repo: Repo) -> tuple[str, InlineKeyboardMarkup]:
    items = await repo.list_broadcasts(5)
    lines = ["📨 <b>Рассылки</b>", ""]
    if items:
        for item in items:
            lines.append(
                f"• #{item['id']} · {_status_label(str(item['status']))} · "
                f"отправлено {item['sent']} из {item['total']} · ошибок {item['failed']} · "
                f"{format_local_time(item.get('created_at'))}"
            )
    else:
        lines.append("Рассылок ещё не было.")
    lines.append("")
    lines.append("Нажми «Новая рассылка», чтобы собрать сообщение.")
    return "\n".join(lines), simple_keyboard(
        [
            [("➕ Новая рассылка", "adm:bc:new", "primary")],
            [("🔄 Обновить", "adm:bc", "success")],
            [("⬅️ В панель", "adm:home")],
        ]
    )


@router.callback_query(F.data == "adm:bc", AdminFilter())
async def cb_bc(callback: CallbackQuery, admin: AdminContext, repo: Repo, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "broadcast"):
        return
    await state.set_state(None)
    await state.update_data(bc=None)
    await callback.answer()
    text, markup = await menu_view(repo)
    await edit(callback, text, markup)


@router.callback_query(F.data == "adm:bc:new", AdminFilter())
async def cb_bc_new(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "broadcast"):
        return
    await state.set_state(None)
    await state.update_data(bc=None)
    await callback.answer()
    rows = [[(TYPE_LABELS[t], f"adm:bc:type:{t}", "success")] for t in ("text", "photo", "video", "document", "audio", "voice")]
    rows.append([("✖️ Отмена", "adm:bc", "danger")])
    await edit(callback, "📨 <b>Новая рассылка</b>\n\nВыбери тип сообщения:", simple_keyboard(rows))


@router.callback_query(F.data.startswith("adm:bc:type:"), AdminFilter())
async def cb_bc_type(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "broadcast"):
        return
    kind = (callback.data or "").split(":")[3]
    if kind not in ALLOWED_TYPES:
        await callback.answer("Неизвестный тип", show_alert=True)
        return
    await callback.answer()
    await state.set_state(BroadcastStates.content)
    await state.update_data(bc={"type": kind, "text": None, "file_id": None, "caption": None, "buttons": []})
    await edit(
        callback,
        f"📨 <b>{TYPE_LABELS[kind]}</b>\n\n{TYPE_PROMPTS[kind]}\n\nПришли содержимое одним сообщением.",
        simple_keyboard([[("✖️ Отмена", "adm:bc", "danger")]]),
    )


def _extract_payload(message: Message, kind: str) -> dict | None:
    """Достаёт содержимое для рассылки из сообщения. None — сообщение не того типа."""
    if kind == "text":
        text = (message.text or "").strip()
        if not text:
            return None
        return {"type": "text", "text": text, "file_id": None, "caption": None, "buttons": []}
    file_id: str | None = None
    if kind == "photo":
        if not message.photo:
            return None
        file_id = message.photo[-1].file_id
    elif kind == "video":
        if message.video is None:
            return None
        file_id = message.video.file_id
    elif kind == "document":
        if message.document is None:
            return None
        file_id = message.document.file_id
    elif kind == "audio":
        if message.audio is None:
            return None
        file_id = message.audio.file_id
    elif kind == "voice":
        if message.voice is None:
            return None
        file_id = message.voice.file_id
    caption = message.html_text if message.caption else None
    if caption and len(caption) > 1024:
        return None
    return {"type": kind, "text": None, "file_id": file_id, "caption": caption, "buttons": []}


def preview_keyboard(buttons_count: int, recipients: int) -> InlineKeyboardMarkup:
    return simple_keyboard(
        [
            [(f"▶️ Отправить всем ({recipients})", "adm:bc:send", "primary")],
            [(f"➕ Добавить URL-кнопку ({buttons_count})", "adm:bc:addbtn", "primary")],
            [("✏️ Заменить содержимое", "adm:bc:new", "primary")],
            [("✖️ Отмена", "adm:bc", "danger")],
        ]
    )


async def _show_preview(target: Message, payload: dict, recipients: int) -> None:
    obj = BroadcastPayload.from_json(_json(payload))
    await send_payload(target.bot, target.chat.id, obj)
    await target.answer(
        f"👁 <b>Предпросмотр готов</b>\n\n{obj.summary()}\nПолучателей: {recipients}\n\n"
        "Проверь сообщение выше. Если всё верно — отправь всем.",
        reply_markup=preview_keyboard(sum(len(r) for r in obj.buttons), recipients),
    )


def _json(payload: dict) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False)


@router.message(BroadcastStates.content, AdminFilter())
async def on_bc_content(message: Message, admin: AdminContext, repo: Repo, state: FSMContext) -> None:
    if not admin.can("broadcast"):
        await state.clear()
        return
    if (message.text or "").startswith("/"):
        await message.answer("Пришли содержимое рассылки (не команду) или нажми «Отмена» в сообщении выше.")
        return
    data = await state.get_data()
    bc = data.get("bc") or {}
    kind = bc.get("type") or "text"
    payload = _extract_payload(message, kind)
    if payload is None:
        await message.answer(f"⚠️ Это не подходит для типа «{TYPE_LABELS.get(kind, kind)}». {TYPE_PROMPTS.get(kind, '')}")
        return
    payload["buttons"] = list(bc.get("buttons") or [])
    recipients = len(await repo.user_ids_for_broadcast())
    if recipients == 0:
        await state.clear()
        await message.answer("⚠️ Нет пользователей для рассылки. Сначала кто-то должен запустить бота.")
        return
    try:
        await _show_preview(message, payload, recipients)
    except TelegramBadRequest as exc:
        log_text = "⚠️ Telegram не принял сообщение. Проверь HTML-разметку и пришли содержимое ещё раз."
        if "can't parse" in str(exc).lower():
            await message.answer(log_text)
            return
        await message.answer(f"⚠️ Ошибка Telegram: {str(exc)[:200]}")
        return
    await state.update_data(bc=payload)
    await state.set_state(None)


@router.callback_query(F.data == "adm:bc:addbtn", AdminFilter())
async def cb_bc_addbtn(callback: CallbackQuery, admin: AdminContext, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "broadcast"):
        return
    data = await state.get_data()
    if not data.get("bc"):
        await callback.answer("Черновик не найден. Начни заново.", show_alert=True)
        return
    await callback.answer()
    await state.set_state(BroadcastStates.button)
    await edit(
        callback,
        "➕ Пришли кнопку в формате:\n<code>Текст кнопки | https://ссылка</code>\n"
        "Можно использовать <code>@username</code> или <code>t.me/username</code> — превратится в ссылку.\n\n"
        "Можно добавить несколько кнопок по очереди (до 8).",
        simple_keyboard([[("✖️ Отмена", "adm:bc:new", "danger")]]),
    )


@router.message(BroadcastStates.button, AdminFilter())
async def on_bc_button(message: Message, admin: AdminContext, repo: Repo, state: FSMContext) -> None:
    if not admin.can("broadcast"):
        await state.clear()
        return
    raw = (message.text or "").strip()
    if "|" not in raw:
        await message.answer("⚠️ Нужен формат «Текст кнопки | https://ссылка». Попробуй ещё раз или нажми «Отмена».")
        return
    text, url = [part.strip() for part in raw.split("|", 1)]
    # Удобство: @username и t.me/... превращаем в полную ссылку.
    if url.startswith("@"):
        url = "https://t.me/" + url.lstrip("@")
    elif url.lower().startswith(("t.me/", "telegram.me/")):
        url = "https://" + url
    if not text or len(text) > 64:
        await message.answer("⚠️ Текст кнопки должен быть от 1 до 64 символов.")
        return
    if not url.startswith(("http://", "https://")):
        await message.answer("⚠️ Ссылка должна начинаться с http:// или https://, либо @username, либо t.me/…")
        return
    data = await state.get_data()
    bc = data.get("bc")
    if not bc:
        await state.clear()
        await message.answer("Черновик потерян. Начни рассылку заново: /admin → Рассылки.")
        return
    buttons = list(bc.get("buttons") or [])
    if sum(len(r) for r in buttons) >= 8:
        await message.answer("⚠️ Достаточно 8 кнопок на рассылку.")
    else:
        buttons.append([{"text": text, "url": url}])
        bc["buttons"] = buttons
        await state.update_data(bc=bc)
    await state.set_state(None)
    recipients = len(await repo.user_ids_for_broadcast())
    await _show_preview(message, bc, recipients)


def _status_text(item: dict, stats: tuple[int, int, int] | None) -> str:
    if stats is not None:
        total, sent, failed = stats
    else:
        total, sent, failed = int(item.get("total") or 0), int(item.get("sent") or 0), int(item.get("failed") or 0)
    return (
        f"📨 <b>Рассылка #{item['id']}</b>\n\n"
        f"Статус: {_status_label(str(item['status']))}\n"
        f"Всего: {total}\n"
        f"✅ Отправлено: {sent}\n"
        f"❌ Ошибок: {failed}"
    )


@router.callback_query(F.data == "adm:bc:send", AdminFilter())
async def cb_bc_send(callback: CallbackQuery, admin: AdminContext, repo: Repo, state: FSMContext, broadcast: BroadcastManager) -> None:
    if not await require_cb(callback, admin, "broadcast"):
        return
    data = await state.get_data()
    payload_dict = data.get("bc")
    if not payload_dict:
        await callback.answer("Черновик не найден. Начни заново.", show_alert=True)
        return
    await callback.answer("Запускаю рассылку…")
    payload = BroadcastPayload.from_json(_json(payload_dict))
    user_ids = await repo.user_ids_for_broadcast()
    bid = await repo.create_broadcast(admin.user_id, payload.to_json(), total=len(user_ids))
    broadcast.start(bid, payload, user_ids)
    await repo.add_event(admin.user_id, "broadcast", f"запущена рассылка #{bid} на {len(user_ids)}")
    await state.set_state(None)
    await state.update_data(bc=None)
    item = await repo.get_broadcast(bid)
    if item is None:
        return
    await edit(
        callback,
        _status_text(item, broadcast.stats(bid)),
        simple_keyboard(
            [
                [("🔄 Обновить", f"adm:bc:stat:{bid}", "success")],
                [("🖼 Остановить", f"adm:bc:cancel:{bid}", "danger")],
                [("⬅️ К рассылкам", "adm:bc")],
            ]
        ),
    )


@router.callback_query(F.data.startswith("adm:bc:stat:"), AdminFilter())
async def cb_bc_stat(callback: CallbackQuery, admin: AdminContext, repo: Repo, broadcast: BroadcastManager) -> None:
    if not await require_cb(callback, admin, "broadcast"):
        return
    try:
        bid = int((callback.data or "").split(":")[3])
    except (IndexError, ValueError):
        await callback.answer()
        return
    item = await repo.get_broadcast(bid)
    await callback.answer("Обновлено")
    if item is None:
        await edit(callback, "Рассылка не найдена.", simple_keyboard([[("⬅️ К рассылкам", "adm:bc")]]))
        return
    stats = broadcast.stats(bid)
    if item["status"] == "sending" and stats is not None:
        item = {**item, "total": stats[0], "sent": stats[1], "failed": stats[2]}
    rows = []
    if broadcast.is_running(bid):
        rows.append([("🔄 Обновить", f"adm:bc:stat:{bid}", "success")])
        rows.append([("🖼 Остановить", f"adm:bc:cancel:{bid}", "danger")])
    rows.append([("⬅️ К рассылкам", "adm:bc")])
    await edit(callback, _status_text(item, stats), simple_keyboard(rows))


@router.callback_query(F.data.startswith("adm:bc:cancel:"), AdminFilter())
async def cb_bc_cancel(callback: CallbackQuery, admin: AdminContext, repo: Repo, broadcast: BroadcastManager) -> None:
    if not await require_cb(callback, admin, "broadcast"):
        return
    try:
        bid = int((callback.data or "").split(":")[3])
    except (IndexError, ValueError):
        await callback.answer()
        return
    if broadcast.cancel(bid):
        await callback.answer("Останавливаю рассылку…")
        await repo.add_event(admin.user_id, "broadcast", f"остановлена рассылка #{bid}")
    else:
        await callback.answer("Рассылка уже не идёт.")
    item = await repo.get_broadcast(bid)
    if item is not None:
        rows = [[("🔄 Обновить", f"adm:bc:stat:{bid}", "success")], [("⬅️ К рассылкам", "adm:bc")]]
        await edit(callback, _status_text(item, broadcast.stats(bid)), simple_keyboard(rows))
