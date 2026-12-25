from datetime import datetime
from types import SimpleNamespace

from aiogram.types import CallbackQuery, Chat, Message, User

from admin.guard import AdminFilter, panel_keyboard, require_cb
from services.permissions import AdminContext


class FakeRepo:
    def __init__(self, admins=None):
        self.admins = admins or {}

    async def get_admin(self, user_id):
        return self.admins.get(user_id)


SETTINGS = SimpleNamespace(owner_id=10, admin_ids=frozenset())


def make_message(user_id, chat_type="private"):
    return Message.model_construct(
        message_id=1,
        date=datetime.now(),
        chat=Chat.model_construct(id=1, type=chat_type),
        from_user=User.model_construct(id=user_id, is_bot=False, first_name="U"),
        text="/admin",
    )


def make_callback(user_id, chat_type="private", data="adm:home"):
    message = Message.model_construct(
        message_id=1,
        date=datetime.now(),
        chat=Chat.model_construct(id=1, type=chat_type),
        from_user=User.model_construct(id=10, is_bot=False, first_name="U"),
        text="x",
    )
    return CallbackQuery.model_construct(
        id="1",
        from_user=User.model_construct(id=user_id, is_bot=False, first_name="U"),
        chat_instance="ci",
        data=data,
        message=message,
    )


async def test_owner_passes_admin_filter_in_private():
    result = await AdminFilter()(make_message(10), repo=FakeRepo(), settings=SETTINGS)
    assert isinstance(result, dict) and result["admin"].is_owner


async def test_stranger_fails_admin_filter():
    result = await AdminFilter()(make_message(99), repo=FakeRepo(), settings=SETTINGS)
    assert result is False


async def test_admin_with_permissions_passes():
    repo = FakeRepo({20: {"user_id": 20, "permissions": "stats,logs"}})
    result = await AdminFilter()(make_message(20), repo=repo, settings=SETTINGS)
    assert isinstance(result, dict) and result["admin"].can("stats")
    assert not result["admin"].can("broadcast")


async def test_admin_without_permissions_fails():
    repo = FakeRepo({21: {"user_id": 21, "permissions": ""}})
    assert await AdminFilter()(make_message(21), repo=repo, settings=SETTINGS) is False


async def test_admin_filter_blocks_groups():
    assert await AdminFilter()(make_message(10, chat_type="group"), repo=FakeRepo(), settings=SETTINGS) is False
    callback = make_callback(10, chat_type="supergroup")
    assert await AdminFilter()(callback, repo=FakeRepo(), settings=SETTINGS) is False


async def test_admin_filter_callback_private():
    result = await AdminFilter()(make_callback(10), repo=FakeRepo(), settings=SETTINGS)
    assert isinstance(result, dict) and result["admin"].is_owner


class FakeCallback:
    def __init__(self):
        self.answers = []

    async def answer(self, text=None, show_alert=False):
        self.answers.append((text, show_alert))


async def test_require_cb_checks_permission():
    cb = FakeCallback()
    admin = AdminContext(20, False, frozenset({"stats"}))
    assert await require_cb(cb, admin, "stats") is True
    assert cb.answers == []
    assert await require_cb(cb, admin, "users") is False
    assert "Нет доступа" in cb.answers[-1][0]
    assert await require_cb(cb, None, "stats") is False


def test_panel_keyboard_respects_permissions():
    limited = AdminContext(20, False, frozenset({"stats", "logs"}))
    labels = [b.text for row in panel_keyboard(limited).inline_keyboard for b in row]
    assert any("Статистика" in label for label in labels)
    assert any("Журнал" in label for label in labels)
    assert not any("Пользователи" in label or "Рассылки" in label or "Администраторы" in label for label in labels)

    owner = AdminContext(10, True, frozenset())
    owner_labels = [b.text for row in panel_keyboard(owner).inline_keyboard for b in row]
    assert "👑 Администраторы" in owner_labels
    assert any("Рассылки" in label for label in owner_labels)
