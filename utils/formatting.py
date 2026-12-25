from __future__ import annotations

import re

KB = 1024
MB = KB * 1024
GB = MB * 1024


def _num(value: float, digits: int) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def human_size(num_bytes: float | int | None) -> str:
    if num_bytes is None:
        return "?"
    size = float(num_bytes)
    if size < KB:
        return f"{int(size)} Б"
    if size < MB:
        return f"{_num(size / KB, 0)} КБ"
    if size < GB:
        return f"{_num(size / MB, 1)} МБ"
    return f"{_num(size / GB, 2)} ГБ"


def human_speed(bytes_per_second: float | None) -> str:
    if not bytes_per_second or bytes_per_second <= 0:
        return ""
    return f"{human_size(bytes_per_second)}/с"


def human_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "?"
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def plural(number: int, one: str, few: str, many: str) -> str:
    n = abs(number) % 100
    if 11 <= n <= 19:
        return many
    n %= 10
    if n == 1:
        return one
    if 2 <= n <= 4:
        return few
    return many


def progress_bar(percent: float, width: int = 10) -> str:
    clamped = max(0.0, min(100.0, percent))
    filled = int(round(clamped / 100 * width))
    return "█" * filled + "░" * (width - filled)


def build_filename(title: str, ext: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title or "")
    cleaned = " ".join(cleaned.split()).strip(" .")
    cleaned = cleaned[:80].strip(" .") or "file"
    ext = re.sub(r"[^a-z0-9]", "", (ext or "").lower())
    return f"{cleaned}.{ext}" if ext else cleaned
