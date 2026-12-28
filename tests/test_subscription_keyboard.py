from keyboards.user import subscription_keyboard


def _buttons(markup):
    return [(b.text, b.url, b.callback_data) for row in markup.inline_keyboard for b in row]


def test_subscription_keyboard_channel_button_is_url():
    channels = [{"chat_id": "@mychannel", "title": "Мой канал"}]
    markup = subscription_keyboard("ru", channels)
    buttons = _buttons(markup)
    # channel button has url, no callback_data
    channel_btns = [b for b in buttons if b[0].startswith("📢")]
    assert len(channel_btns) == 1
    assert channel_btns[0][1] == "https://t.me/mychannel"
    assert channel_btns[0][2] is None
    # check and menu have callback_data
    check_btns = [b for b in buttons if b[2] == "sub:check"]
    menu_btns = [b for b in buttons if b[2] == "m:menu"]
    assert len(check_btns) == 1
    assert check_btns[0][1] is None
    assert len(menu_btns) == 1
    assert menu_btns[0][1] is None


def test_subscription_keyboard_numeric_id_no_url_button():
    channels = [{"chat_id": "-1001234567890", "title": "Приватный"}]
    markup = subscription_keyboard("ru", channels)
    buttons = _buttons(markup)
    channel_btns = [b for b in buttons if b[0].startswith("📢")]
    assert channel_btns == []
    assert any(b[2] == "sub:check" for b in buttons)
    assert any(b[2] == "m:menu" for b in buttons)
