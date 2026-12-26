"""Отмена ввода: «Отмена» и /cancel сбрасывают состояние и ведут в главное меню."""

from types import SimpleNamespace

import pytest

from admin import broadcast as admin_broadcast
from admin import cookies as admin_cookies
from admin import limits as admin_limits
from admin import panel as admin_panel
from admin import security as admin_security
from admin import subscription as admin_subscription
from admin import support as admin_support
from admin import users as admin_users
from middleware.cancel import InputCancelMiddleware, is_cancel_callback, is_cancel_text
from utils import i18n


class FakeUser:
    id = 10
    is_bot = False
    username = "owner"
    first_name = "Owner"
    language_code = "ru"


class FakeMessage:
    def __init__(self, text=""):
        self.text = text
        self.from_user = FakeUser()
        self.chat = SimpleNamespace(id=10, type="private")
        self.sent = []
        self.markups = []

    async def answer(self, text="", reply_markup=None, **kwargs):
        self.sent.append(text)
        self.markups.append(reply_markup)
        return FakeMessage(text)


class FakeCallback:
    def __init__(self, data):
        self.data = data
        self.from_user = FakeUser()
        self.message = FakeMessage()
        self.answers = []

    async def answer(self, text=None, show_alert=False):
        self.answers.append((text, show_alert))


class FakeState:
    def __init__(self, state=None, data=None):
        self.state = state
        self.data = dict(data or {})
        self.cleared = False

    async def clear(self):
        self.state = None
        self.data = {}
        self.cleared = True


@pytest.mark.parametrize("text", ["Отмена", " отмена ", "ОТМЕНА", "/cancel", "/cancel@mybot", "✖️ Отмена", "cancel"])
def test_is_cancel_text_matches(text):
    assert is_cancel_text(text) is True


@pytest.mark.parametrize("text", ["", None, "123", "Отмена загрузки", "/cancel_all", "нет"])
def test_is_cancel_text_ignores_other_text(text):
    assert is_cancel_text(text) is False


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("adm:limits", True),
        ("adm:security", True),
        ("adm:sub", True),
        ("adm:support", True),
        ("adm:opts", True),
        ("adm:admins", True),
        ("adm:cookies", True),
        ("adm:bc", True),
        ("adm:bc:new", True),
        ("adm:users:0", True),
        ("adm:home", False),
        ("adm:limits:save", False),
        ("m:video", False),
        (None, False),
    ],
)
def test_is_cancel_callback(data, expected):
    assert is_cancel_callback(data) is expected


@pytest.mark.parametrize(
    "state_value",
    [
        admin_limits.LimitStates.value,
        admin_security.SecurityStates.cooldown,
        admin_panel.PanelStates.welcome,
        admin_panel.PanelStates.about,
        admin_panel.PanelStates.new_user_notify,
        admin_panel.PanelStates.add_admin,
        admin_support.SupportStates.edit_text,
        admin_support.SupportStates.edit_contact,
        admin_subscription.SubStates.add_channel,
        admin_subscription.SubStates.edit_text,
        admin_users.UserSearchStates.query,
        admin_cookies.CookiesStates.upload,
        admin_broadcast.BroadcastStates.content,
        admin_broadcast.BroadcastStates.button,
    ],
)
@pytest.mark.parametrize("text", ["Отмена", "/cancel"])
async def test_cancel_text_clears_state_and_shows_main_menu(state_value, text):
    state = FakeState(state=state_value, data={"limit_key": "daily"})
    message = FakeMessage(text)
    called = []

    async def handler(event, data):
        called.append(event)

    result = await InputCancelMiddleware()(handler, message, {"state": state, "lang": "ru"})

    assert result is None
    assert called == []
    assert state.cleared and state.state is None and state.data == {}
    assert message.sent[-2] == "✖️ Действие отменено. Возвращаю в главное меню."
    assert message.sent[-1] == i18n.t("ru", "menu_title")
    menu_buttons = [(b.text, b.callback_data) for row in message.markups[-1].inline_keyboard for b in row]
    assert ("🎬 Скачать видео", "m:video") in menu_buttons


async def _noop(event, data):
    return None


async def test_cancel_text_in_english():
    state = FakeState(state=admin_limits.LimitStates.value)
    message = FakeMessage("/cancel")
    await InputCancelMiddleware()(_noop, message, {"state": state, "lang": "en"})
    assert state.cleared
    assert message.sent[-2] == "✖️ Действие отменено. Возвращаю в главное меню."
    assert message.sent[-1] == i18n.t("en", "menu_title")
    buttons = [b.callback_data for row in message.markups[-1].inline_keyboard for b in row]
    assert "m:video" in buttons


async def test_normal_input_reaches_handler_and_keeps_state():
    state = FakeState(state=admin_limits.LimitStates.value, data={"limit_key": "daily"})
    message = FakeMessage("42")
    called = []

    async def handler(event, data):
        called.append(event)
        return "ok"

    result = await InputCancelMiddleware()(handler, message, {"state": state})

    assert result == "ok" and called == [message]
    assert not state.cleared and state.state is admin_limits.LimitStates.value
    assert message.sent == []


async def test_cancel_without_state_passes_through():
    message = FakeMessage("Отмена")
    called = []

    async def handler(event, data):
        called.append(event)

    await InputCancelMiddleware()(handler, message, {})
    assert called == [message]
    assert message.sent == []


async def test_inline_cancel_callback_clears_state_before_handler():
    state = FakeState(state=admin_limits.LimitStates.value, data={"limit_key": "size"})
    callback = FakeCallback("adm:limits")
    called = []

    async def handler(event, data):
        called.append(event)

    await InputCancelMiddleware()(handler, callback, {"state": state})

    assert called == [callback]
    assert state.cleared and state.state is None and state.data == {}


async def test_other_callback_keeps_state():
    state = FakeState(state=admin_limits.LimitStates.value)
    callback = FakeCallback("adm:home")
    await InputCancelMiddleware()(_noop, callback, {"state": state})
    assert not state.cleared and state.state is admin_limits.LimitStates.value
