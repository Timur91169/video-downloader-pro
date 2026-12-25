from __future__ import annotations

import contextlib
import logging
import shutil
import time
from pathlib import Path

log = logging.getLogger(__name__)


def _newest_mtime(directory: Path) -> float:
    newest = 0.0
    with contextlib.suppress(OSError):
        newest = directory.stat().st_mtime
    try:
        for item in directory.rglob("*"):
            with contextlib.suppress(OSError):
                newest = max(newest, item.stat().st_mtime)
    except OSError:
        pass
    return newest


def cleanup_stale(
    path: Path,
    max_age_seconds: float | None = None,
    *,
    now: float | None = None,
) -> int:
    """Удаляет старые файлы и папки из временной директории.

    max_age_seconds=None — удалить всё содержимое (чистка при старте).
    Возвращает число удалённых объектов.
    """
    if not path.exists():
        return 0
    moment = time.time() if now is None else now
    cutoff = None if max_age_seconds is None else moment - max_age_seconds
    try:
        children = list(path.iterdir())
    except OSError as exc:
        log.debug("не удалось прочитать %s: %s", path, exc)
        return 0
    removed = 0
    for child in children:
        try:
            if child.is_dir():
                if cutoff is None or _newest_mtime(child) < cutoff:
                    shutil.rmtree(child, ignore_errors=True)
                    removed += 1
            elif cutoff is None or child.stat().st_mtime < cutoff:
                child.unlink(missing_ok=True)
                removed += 1
        except OSError as exc:
            log.debug("не удалось удалить %s: %s", child, exc)
    return removed


def delete_tree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def directory_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    try:
        for item in path.rglob("*"):
            if item.is_file():
                with contextlib.suppress(OSError):
                    total += item.stat().st_size
    except OSError:
        pass
    return total


def cleanup_over_limit(
    path: Path,
    max_bytes: int,
    *,
    min_age_seconds: float = 60.0,
    now: float | None = None,
) -> int:
    """Удаляет самые старые объекты в папке, пока её размер не станет <= max_bytes.

    Свежие объекты (моложе min_age_seconds) не трогает — там может идти загрузка.
    """
    if not path.exists() or max_bytes <= 0:
        return 0
    moment = time.time() if now is None else now
    total = directory_size(path)
    if total <= max_bytes:
        return 0
    entries: list[tuple[float, Path, int]] = []
    try:
        children = list(path.iterdir())
    except OSError:
        return 0
    for child in children:
        try:
            mtime = _newest_mtime(child) if child.is_dir() else child.stat().st_mtime
            if moment - mtime < min_age_seconds:
                continue
            size = directory_size(child) if child.is_dir() else child.stat().st_size
        except OSError:
            continue
        entries.append((mtime, child, size))
    entries.sort(key=lambda item: item[0])
    removed = 0
    for _mtime, child, size in entries:
        if total <= max_bytes:
            break
        try:
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
        except OSError:
            continue
        total -= size
        removed += 1
    return removed
