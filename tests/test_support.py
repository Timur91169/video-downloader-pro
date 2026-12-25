"""Раздел поддержки: /support, меню, кнопки, админка, права, миграция."""

from types import SimpleNamespace

import aiosqlite
import pytest

from admin import support as admin_support
from admin.guard import panel_keyboard
from database.db import Database
from database.repo import Repo
from handlers import user as user_handlers
from keyboards.user import help_keyboard, main_menu, support_keyboard
from services.permissions import PERMISSIONS, AdminContext
from services.support import get_support
from utils import i18n
from utils.support import DEFAULT_CONTACT, contact_url, normalize_contact


class FakeUser:
    def __init__(self, uid=42):
        self.id = uid
        self.is_bot = False
        self.username = "tester"
        self.first_name = "Тест"
        self.language_code = "ru"


class FakeMessage:
    def __init__(self, text=""):
        self.text = text
        self.from_user = FakeUser()
        self.chat = SimpleNamespace(id=42, type="private")
        self.sent = []
        self.markups = []
        self.edits = []

    async def answer(self, text="", reply_markup=None, **kwargs):
        self.sent.append(text)
        self.markups.append(reply_markup)
        return FakeMessage(text)

    async def edit_text(self, text, reply_markup=None, **kwargs):
        self.edits.append(text)
        self.markups.append(reply_markup)


class FakeCallback:
    def __init__(self, data, uid=42, message=None):
        self.data = data
        self.from_user = FakeUser(uid)
        self.message = message or FakeMessage()
        self.answers = []

    async def answer(self, text=None, show_alert=False):
        self.answers.append((text, show_alert))


class FakeState:
    def __init__(self):
        self.state = None
        self.cleared = False

    async def set_state(self, state):
        self.state = state

    async def clear(self):
        self.state = None
        self.cleared = True


class FakeBot:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    async def send_message(self, chat_id, text, reply_markup=None, **kwargs):
        if self.fail:
            from aiogram.exceptions import TelegramAPIError

            raise TelegramAPIError(method=None, message="fail")
        self.sent.append((chat_id, text, reply_markup))


@pytest.fixture
async def env(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.connect()
    repo = Repo(db)
    settings = SimpleNamespace(
        owner_id=999,
        admin_ids=frozenset(),
        timezone="Europe/Moscow",
        daily_limit=10,
        max_file_size_mb=50,
    )
    yield repo, settings
    await db.close()


def _buttons(markup):
    return [(b.text, b.url, b.callback_data) for row in markup.inline_keyboard for b in row]


async def test_support_defaults_in_migration(tmp_path):
    path = tmp_path / "old.db"
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(
            """
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO settings VALUES ('welcome_text', 'Старое приветствие');
            CREATE TABLE users (
                user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
                language_code TEXT, created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL
            );
            INSERT INTO users VALUES (5, 'old', 'Старый', 'ru', '2026-01-01', '2026-01-01');
            """
        )
        await conn.commit()
    db = Database(path)
    await db.connect()
    repo = Repo(db)
    try:
        assert await repo.get_setting("support_contact") == DEFAULT_CONTACT
        assert await repo.get_setting("support_show_button") == "1"
        assert await repo.get_setting("support_text") == ""
        # старые данные не потеряны
        assert await repo.get_setting("welcome_text") == "Старое приветствие"
        assert (await repo.get_user(5))["username"] == "old"
    finally:
        await db.close()


async def test_cmd_support_sends_default_text_and_owner_link(env):
    repo, _ = env
    message = FakeMessage("/support")
    await user_handlers.cmd_support(message, repo, "ru")
    assert message.sent[-1] == i18n.t("ru", "support_default_text")
    assert message.sent[-1] == "Если возникли проблемы с ботом или нашли баг, напишите мне. Я постараюсь помочь."
    buttons = _buttons(message.markups[-1])
    assert ("✉️ Написать владельцу", "https://t.me/LunarDance_35", None) in buttons


async def test_cmd_support_works_in_group_and_english(env):
    repo, _ = env
    message = FakeMessage("/support")
    message.chat = SimpleNamespace(id=-100, type="group")
    await user_handlers.cmd_support(message, repo, "en")
    assert message.sent[-1] == i18n.t("en", "support_default_text")
    assert "problems with the bot" in message.sent[-1]
    buttons = _buttons(message.markups[-1])
    assert ("✉️ Message the owner", "https://t.me/LunarDance_35", None) in buttons


async def test_support_uses_custom_text_contact_and_button_toggle(env):
    repo, _ = env
    await repo.set_setting("support_text", "Своё сообщение поддержки")
    await repo.set_setting("support_contact", "@Other_Owner")
    message = FakeMessage("/support")
    await user_handlers.cmd_support(message, repo, "ru")
    assert message.sent[-1] == "Своё сообщение поддержки"
    assert ("✉️ Написать владельцу", "https://t.me/Other_Owner", None) in _buttons(message.markups[-1])

    await repo.set_setting("support_show_button", "0")
    message = FakeMessage("/support")
    await user_handlers.cmd_support(message, repo, "ru")
    assert all(btn[1] is None for btn in _buttons(message.markups[-1]))


async def test_menu_and_help_have_support_button(env):
    repo, _ = env
    menu = _buttons(main_menu("ru"))
    assert ("🆘 Поддержка", None, "m:support") in menu
    help_kb = _buttons(help_keyboard("ru"))
    assert ("🆘 Поддержка", None, "m:support") in help_kb

    # кнопка /help ведёт на тот же экран поддержки
    callback = FakeCallback("m:support")
    await user_handlers.cb_support(callback, repo, "ru")
    assert callback.message.edits[-1] == i18n.t("ru", "support_default_text")
    assert ("✉️ Написать владельцу", "https://t.me/LunarDance_35", None) in _buttons(callback.message.markups[-1])


async def test_help_command_has_support_button(env):
    repo, settings = env
    message = FakeMessage("/help")
    await user_handlers.cmd_help(message, repo, settings, "ru")
    assert ("🆘 Поддержка", None, "m:support") in _buttons(message.markups[-1])


def test_contact_validation_and_url():
    assert normalize_contact("@LunarDance_35") == "@LunarDance_35"
    assert normalize_contact("LunarDance_35") == "@LunarDance_35"
    assert normalize_contact("https://t.me/LunarDance_35") == "https://t.me/LunarDance_35"
    assert normalize_contact("t.me/LunarDance_35") == "https://t.me/LunarDance_35"
    for bad in ("", "   ", "@", "@1bad", "@ab", "not a contact", "ftp://t.me/x", "https://", "https://bad host/x"):
        assert normalize_contact(bad) is None, bad
    assert contact_url("@LunarDance_35") == "https://t.me/LunarDance_35"
    assert contact_url("https://example.com/help") == "https://example.com/help"


async def test_admin_support_section_respects_permissions(env):
    repo, settings = env
    assert "support" in PERMISSIONS
    limited = AdminContext(20, False, frozenset({"stats"}))
    assert not limited.can("support")
    labels = [b.text for row in panel_keyboard(limited).inline_keyboard for b in row]
    assert not any("Поддержка" in label for label in labels)

    with_perm = AdminContext(21, False, frozenset({"support"}))
    assert with_perm.can("support")
    labels = [b.text for row in panel_keyboard(with_perm).inline_keyboard for b in row]
    assert "🆘 Поддержка" in labels
    owner = AdminContext(10, True, frozenset())
    labels = [b.text for row in panel_keyboard(owner).inline_keyboard for b in row]
    assert "🆘 Поддержка" in labels

    # обычный админ без права support получает отказ на сервере
    denied = FakeCallback("adm:support", uid=20)
    await admin_support.cb_support(denied, limited, repo)
    assert denied.answers and "Нет доступа" in denied.answers[-1][0]
    assert denied.message.edits == []

    # админ с правом support открывает раздел
    allowed = FakeCallback("adm:support", uid=21)
    await admin_support.cb_support(allowed, with_perm, repo)
    assert allowed.message.edits and "Поддержка" in allowed.message.edits[-1]

    # владелец тоже
    own = FakeCallback("adm:support", uid=10)
    await admin_support.cb_support(own, owner, repo)
    assert own.message.edits and "Поддержка" in own.message.edits[-1]

    # без права нельзя менять настройки и отправлять тест
    for handler, data in (
        (admin_support.cb_support_text, "adm:support:text"),
        (admin_support.cb_support_contact, "adm:support:contact"),
    ):
        cb = FakeCallback(data, uid=20)
        state = FakeState()
        await handler(cb, limited, state)
        assert "Нет доступа" in cb.answers[-1][0]
        assert state.state is None
    cb = FakeCallback("adm:support:toggle", uid=20)
    await admin_support.cb_support_toggle(cb, limited, repo)
    assert "Нет доступа" in cb.answers[-1][0]

    bot = FakeBot()
    cb = FakeCallback("adm:support:test", uid=20)
    await admin_support.cb_support_test(cb, limited, repo, settings, bot)
    assert "Нет доступа" in cb.answers[-1][0]
    assert bot.sent == []


async def test_admin_changes_text_contact_and_toggle(env):
    repo, settings = env
    admin = AdminContext(10, True, frozenset())
    state = FakeState()

    cb = FakeCallback("adm:support:text", uid=10)
    await admin_support.cb_support_text(cb, admin, state)
    assert state.state is admin_support.SupportStates.edit_text

    message = FakeMessage("Новый текст поддержки")
    await admin_support.on_support_text(message, admin, state, repo)
    assert state.cleared and await repo.get_setting("support_text") == "Новый текст поддержки"
    assert any("сохранён" in text for text in message.sent)

    # сброс на стандартный текст
    state = FakeState()
    message = FakeMessage("-")
    await admin_support.on_support_text(message, admin, state, repo)
    assert await repo.get_setting("support_text") == ""

    # слишком длинный текст не сохраняется
    state = FakeState()
    message = FakeMessage("x" * 1001)
    await admin_support.on_support_text(message, admin, state, repo)
    assert await repo.get_setting("support_text") == ""
    assert any("слишком длинный" in text for text in message.sent)

    # смена контакта: username, потом ссылка
    state = FakeState()
    cb = FakeCallback("adm:support:contact", uid=10)
    await admin_support.cb_support_contact(cb, admin, state)
    assert state.state is admin_support.SupportStates.edit_contact
    message = FakeMessage("@New_Owner")
    await admin_support.on_support_contact(message, admin, state, repo)
    assert await repo.get_setting("support_contact") == "@New_Owner"

    state = FakeState()
    message = FakeMessage("https://example.com/support")
    await admin_support.on_support_contact(message, admin, state, repo)
    assert await repo.get_setting("support_contact") == "https://example.com/support"

    # неверный формат не сохраняется
    state = FakeState()
    state.state = admin_support.SupportStates.edit_contact
    message = FakeMessage("не контакт")
    await admin_support.on_support_contact(message, admin, state, repo)
    assert await repo.get_setting("support_contact") == "https://example.com/support"
    assert any("Неверный формат" in text for text in message.sent)
    assert state.state is admin_support.SupportStates.edit_contact

    # кнопка вкл/выкл
    cb = FakeCallback("adm:support:toggle", uid=10)
    await admin_support.cb_support_toggle(cb, admin, repo)
    assert await repo.get_bool_setting("support_show_button", True) is False
    info = await get_support(repo, "ru")
    assert info.show_button is False and info.url == "https://example.com/support"
    cb = FakeCallback("adm:support:toggle", uid=10)
    await admin_support.cb_support_toggle(cb, admin, repo)
    assert await repo.get_bool_setting("support_show_button", True) is True


async def test_admin_test_button_sends_preview_to_owner(env):
    repo, settings = env
    admin = AdminContext(21, False, frozenset({"support"}))
    await repo.set_setting("support_text", "Текст для теста")
    bot = FakeBot()
    cb = FakeCallback("adm:support:test", uid=21)
    await admin_support.cb_support_test(cb, admin, repo, settings, bot)
    assert cb.answers and "отправлен" in cb.answers[-1][0]
    assert len(bot.sent) == 1
    chat_id, text, markup = bot.sent[0]
    assert chat_id == settings.owner_id
    assert text == "Текст для теста"
    assert ("✉️ Написать владельцу", "https://t.me/LunarDance_35", None) in _buttons(markup)

    # ошибка отправки показывается админу
    bot = FakeBot(fail=True)
    cb = FakeCallback("adm:support:test", uid=21)
    await admin_support.cb_support_test(cb, admin, repo, settings, bot)
    assert cb.answers[-1][1] is True


async def test_support_markup_helper():
    markup = support_keyboard("ru", "https://t.me/LunarDance_35", True, with_menu=False)
    assert _buttons(markup) == [("✉️ Написать владельцу", "https://t.me/LunarDance_35", None)]
    markup = support_keyboard("en", "https://t.me/LunarDance_35", False)
    assert ("✉️ Message the owner", None, None) not in _buttons(markup)
    assert ("🏠 Main menu", None, "m:menu") in _buttons(markup)


def test_free_commands_include_support():
    from middleware.user import FREE_COMMANDS

    assert "support" in FREE_COMMANDS
