"""Проверка и хранение cookies.txt (формат Netscape HTTP Cookie File)."""

from __future__ import annotations

import contextlib
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

MAX_COOKIES_BYTES = 1024 * 1024  # 1 МБ


class CookiesFormatError(ValueError):
    """Файл не похож на cookies.txt в формате Netscape."""


@dataclass(frozen=True)
class CookiesStatus:
    exists: bool
    modified_at: datetime | None = None
    lines: int = 0
    size: int = 0


def cookies_status(path: Path) -> CookiesStatus:
    try:
        stat = path.stat()
    except OSError:
        return CookiesStatus(exists=False)
    if not path.is_file() or stat.st_size == 0:
        return CookiesStatus(exists=False)
    try:
        data = path.read_bytes()
    except OSError:
        return CookiesStatus(exists=False)
    return CookiesStatus(
        exists=True,
        modified_at=datetime.fromtimestamp(stat.st_mtime),
        lines=len(data.splitlines()),
        size=stat.st_size,
    )


def validate_netscape_cookies(data: bytes) -> int:
    """Проверяет файл cookies. Возвращает число cookie. При ошибке — CookiesFormatError."""
    if not data or not data.strip():
        raise CookiesFormatError("Файл пустой.")
    if len(data) > MAX_COOKIES_BYTES:
        raise CookiesFormatError("Файл больше 1 МБ.")
    text = data.decode("utf-8", errors="replace")
    if text.lstrip().startswith(("{", "[")):
        raise CookiesFormatError("Это не Netscape cookies.txt (похоже на JSON).")
    cookies = 0
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 7:
            raise CookiesFormatError(
                f"Строка {number}: нужно 7 полей через табуляцию, а получилось {len(parts)}."
            )
        domain, subdomains, path, secure, expires, name, _value = parts
        if not domain.strip() or not path.strip() or not name.strip():
            raise CookiesFormatError(f"Строка {number}: пустой домен, путь или имя cookie.")
        if subdomains.strip().upper() not in {"TRUE", "FALSE"} or secure.strip().upper() not in {"TRUE", "FALSE"}:
            raise CookiesFormatError(f"Строка {number}: поля TRUE/FALSE записаны неверно.")
        if not expires.strip().isdigit():
            raise CookiesFormatError(f"Строка {number}: срок действия должен быть числом.")
        cookies += 1
    if cookies == 0:
        raise CookiesFormatError("В файле не найдено ни одной cookie.")
    return cookies


def save_cookies(path: Path, data: bytes) -> None:
    """Атомарно сохраняет cookies и закрывает доступ другим пользователям."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    with contextlib.suppress(OSError):
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def remove_cookies(path: Path) -> bool:
    existed = path.is_file()
    path.unlink(missing_ok=True)
    return existed

