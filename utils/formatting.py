from __future__ import annotations

from pathlib import Path

from services.limits import MB


def human_size(num: int | float | None) -> str:
    if num is None:
        return "—"
    num = float(num)
    if num < 1024:
        return f"{num:.0f} Б"
    if num < 1024 * 1024:
        return f"{num / 1024:.1f} КБ"
    if num < 1024 * 1024 * 1024:
        return f"{num / (1024 * 1024):.1f} МБ"
    return f"{num / (1024 * 1024 * 1024):.1f} ГБ"


def human_duration(seconds: int | float | None) -> str:
    if not seconds:
        return "—"
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds} сек"
    if seconds < 3600:
        return f"{seconds // 60} мин {seconds % 60} сек"
    hours = seconds // 3600
    return f"{hours} ч { (seconds % 3600) // 60} мин"


def short_path(path: Path | None) -> str:
    if path is None:
        return "—"
    try:
        return path.name
    except Exception:  # noqa: BLE001
        return str(path)


def progress_bar(percent: float | None, width: int = 12) -> str:
    if percent is None:
        return "[" + "·" * width + "]"
    clamped = min(max(percent, 0.0), 100.0)
    filled = int(round(clamped / 100.0 * width))
    return "[" + "█" * filled + "·" * (width - filled) + "]"
