"""Помощники раздела поддержки: контакт владельца и значения по умолчанию."""

from __future__ import annotations

import re
from urllib.parse import urlparse

DEFAULT_CONTACT = "@LunarDance_35"

# Ключи settings, которые база добавляет при миграции.
DEFAULT_SETTINGS: dict[str, str] = {
    "support_text": "",
    "support_contact": DEFAULT_CONTACT,
    "support_show_button": "1",
}

USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")
HOST_RE = re.compile(
    r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$",
    re.IGNORECASE,
)


def normalize_contact(raw: str | None) -> str | None:
    """Проверяет username или ссылку. Возвращает нормализованный контакт или None."""
    value = (raw or "").strip()
    if not value:
        return None
    if value.lower().startswith(("http://", "https://")):
        if any(ch.isspace() for ch in value):
            return None
        parsed = urlparse(value)
        host = parsed.hostname or ""
        if parsed.scheme.lower() not in {"http", "https"} or not HOST_RE.match(host):
            return None
        return value
    if value.lower().startswith(("t.me/", "telegram.me/")):
        rest = value.split("/", 1)[1]
        if not rest or any(ch.isspace() for ch in value):
            return None
        return f"https://t.me/{rest}"
    if value.startswith("@"):
        name = value[1:]
        return f"@{name}" if USERNAME_RE.match(name) else None
    if USERNAME_RE.match(value):
        return f"@{value}"
    return None


def contact_url(contact: str | None) -> str:
    """Ссылка для кнопки: username превращается в https://t.me/username."""
    value = (contact or DEFAULT_CONTACT).strip()
    if value.lower().startswith(("http://", "https://")):
        return value
    return f"https://t.me/{value.lstrip('@')}"
