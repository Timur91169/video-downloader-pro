from utils import i18n


def test_languages_have_same_keys():
    ru = set(i18n.STRINGS["ru"])
    en = set(i18n.STRINGS["en"])
    assert ru == en, f"разница: {ru ^ en}"


def test_no_empty_strings():
    for lang, table in i18n.STRINGS.items():
        for key, value in table.items():
            assert value and value.strip(), f"{lang}.{key} пустой"
    for lang, table in i18n.QUALITY_LABELS.items():
        for key, value in table.items():
            assert value and value.strip(), f"{lang}.{key} пустой"


def test_default_welcome_matches_spec():
    text = i18n.DEFAULT_WELCOME_RU
    assert text.startswith("Добро пожаловать в Video Downloader PRO!")
    assert "Готов начать? Отправь ссылку на видео!" in text
    for line in ("🎬 Видео в разных качествах.", "🎵 Отдельное скачивание аудио.", "⚡ Быстрая обработка.", "📁 Удобный выбор формата.", "🛡️ Безопасная обработка файлов."):
        assert line in text


def test_welcome_has_ten_features():
    for text, header in ((i18n.DEFAULT_WELCOME_RU, "Возможности:\n"), (i18n.DEFAULT_WELCOME_EN, "Features:\n")):
        block = text.split(header, 1)[1].split("\n\n", 1)[0]
        assert len(block.splitlines()) == 10


def test_t_formats_and_fallback():
    assert i18n.t("ru", "daily_limit", limit=5).endswith("5 загрузок в день. Возвращайся завтра.")
    assert "Daily limit reached: 3" in i18n.t("en", "daily_limit", limit=3)
    assert i18n.t("zz", "on") == "вкл"
    assert i18n.t("en", "unknown_key") == "unknown_key"
    # пропущенный параметр не роняет интерфейс
    assert "{limit}" in i18n.t("ru", "daily_limit")


def test_quality_name():
    assert i18n.quality_name("ru", "best") == "Лучшее"
    assert i18n.quality_name("en", "best") == "Best"
    assert i18n.quality_name("en", "720") == "720p"
    assert i18n.quality_name(None, "auto") == "Авто"
