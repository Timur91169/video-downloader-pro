from __future__ import annotations

from types import SimpleNamespace

from admin.guard import panel_keyboard, simple_keyboard
from keyboards.user import (
    audio_keyboard,
    card_keyboard,
    close_keyboard,
    downloads_keyboard,
    main_menu,
    progress_keyboard,
    settings_keyboard,
)
from services.permissions import AdminContext


def _styles(markup):
    return {b.text: b.style for row in markup.inline_keyboard for b in row}


def test_main_menu_styles():
    styles = _styles(main_menu("ru"))
    assert styles["🎬 Скачать видео"] == "primary"
    assert styles["🎵 Скачать аудио"] == "primary"
    assert styles["🆘 Поддержка"] == "success"
    assert styles["📥 Мои загрузки"] is None


def test_close_and_cancel_are_danger():
    assert _styles(close_keyboard("ru"))["✖️ Закрыть"] == "danger"
    assert _styles(progress_keyboard(1))["✖️ Отмена"] == "danger"


def test_card_keyboard_styles():
    info = SimpleNamespace(is_gallery=False, is_playlist=False, qualities=["best", "720"], has_video=True, items=[])
    styles = _styles(card_keyboard("ru", "t", info, None))
    assert styles["✨ Лучшее"] == "primary"
    assert styles["✖️ Закрыть"] == "danger"
    assert styles["🎵 Только аудио"] == "primary"


def test_card_keyboard_shows_size_hints():
    mb = 1024 * 1024
    info = SimpleNamespace(
        is_gallery=False,
        is_playlist=False,
        qualities=["best", "720", "360"],
        has_video=True,
        items=[],
        size_hints={"best": 40 * mb, "720": 20 * mb, "360": 8 * mb, "audio": 3 * mb},
    )
    styles = _styles(card_keyboard("ru", "t", info, None))
    assert "✨ Лучшее · ~40 МБ" in styles
    assert "720p · ~20 МБ" in styles
    assert "360p · ~8 МБ" in styles
    assert "🎵 Только аудио · ~3 МБ" in styles
    assert "🤖 Авто" in styles


def test_audio_and_downloads_styles():
    audio = _styles(audio_keyboard("ru", "t"))
    assert audio["🎵 M4A · без конвертации"] == "primary"
    assert audio["⬅️ Назад"] is None
    downloads = _styles(downloads_keyboard("ru"))
    assert downloads["🔄 Обновить"] == "success"
    assert downloads["🏠 Главное меню"] is None
    with_rows = _styles(downloads_keyboard("ru", [{"id": 7}, {"id": 3}]))
    assert with_rows["🔁 Повторить 1"] == "primary"
    assert with_rows["🗑 Убрать 1"] == "danger"
    assert with_rows["🔁 Повторить 2"] == "primary"
    assert with_rows["🔄 Обновить"] == "success"


def test_settings_selected_language_is_success():
    prefs = SimpleNamespace(pref_quality="auto", pref_format="mp4", language="ru", notifications=True)
    styles = _styles(settings_keyboard("ru", prefs))
    assert styles["✅ Русский"] == "success"
    assert styles["English"] is None


def test_admin_panel_buttons_are_primary():
    owner = AdminContext(user_id=1, is_owner=True, permissions=frozenset())
    styles = _styles(panel_keyboard(owner))
    assert styles["📊 Статистика"] == "primary"
    assert styles["👑 Администраторы"] == "primary"


def test_simple_keyboard_styles():
    markup = simple_keyboard([["Главное", "adm:home", "primary"], ["Отмена", "adm:bc", "danger"]]) if False else simple_keyboard([[("Главное", "adm:home", "primary"), ("Отмена", "adm:bc", "danger")], [("Назад", "adm:bc")]])
    styles = _styles(markup)
    assert styles["Главное"] == "primary"
    assert styles["Отмена"] == "danger"
    assert styles["Назад"] is None
