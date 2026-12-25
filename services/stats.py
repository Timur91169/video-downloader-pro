"""Статистика и нагрузка сервера из реальных источников."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from database.repo import Repo
from services.limits import utc_now_iso


@dataclass(frozen=True)
class MemoryInfo:
    total: int
    available: int


def read_memory() -> MemoryInfo | None:
    """Оперативная память из /proc/meminfo (Linux). None, если файла нет."""
    path = Path("/proc/meminfo")
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    values: dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, raw = line.split(":", 1)
        parts = raw.split()
        if not parts:
            continue
        try:
            values[key.strip()] = int(parts[0]) * 1024
        except ValueError:
            continue
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    if available is None and "MemFree" in values:
        available = values.get("MemFree", 0) + values.get("Buffers", 0) + values.get("Cached", 0)
    if not total:
        return None
    return MemoryInfo(total=total, available=int(available or 0))


def read_disk(path: Path) -> tuple[int, int, int] | None:
    """(всего, занято, свободно) на диске с папкой path."""
    try:
        usage = shutil.disk_usage(path if path.exists() else path.parent)
    except OSError:
        return None
    return usage.total, usage.used, usage.free


def _days_ago_iso(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


async def collect_stats(repo: Repo, temp_dir: Path) -> dict[str, Any]:
    today = _days_ago_iso(0)
    day_start = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    week_start = _days_ago_iso(7)
    return {
        "users_total": await repo.count_users(),
        "users_today": await repo.count_users_since(day_start),
        "users_week": await repo.count_users_since(week_start),
        "users_all_today": await repo.count_users_since(today),
        "downloads_total": await repo.count_downloads(),
        "downloads_done": await repo.count_downloads("done"),
        "downloads_failed": await repo.count_downloads("failed"),
        "downloads_too_large": await repo.count_downloads("too_large"),
        "downloads_cancelled": await repo.count_downloads("cancelled"),
        "downloads_today": await repo.count_downloads(since_iso=day_start),
        "active_users_week": await repo.active_users_count(week_start),
        "top_platforms": await repo.top_platforms(5),
        "top_formats": await repo.top_formats(5),
        "memory": read_memory(),
        "disk": read_disk(temp_dir),
        "errors": await repo.list_errors(5),
        "now": utc_now_iso(),
    }
