from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version

log = logging.getLogger(__name__)


def ytdlp_version() -> str:
    try:
        return version("yt-dlp")
    except PackageNotFoundError:
        return "неизвестно"


def _tail(text: str, limit: int = 300) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return "…" + text[-limit:]


async def update_ytdlp(timeout: int = 180) -> tuple[bool, str]:
    """Обновляет пакет yt-dlp через pip. Возвращает (успех, текст для человека)."""
    before = ytdlp_version()
    ok, output = await asyncio.to_thread(_run_pip_update, timeout)
    after = ytdlp_version()
    if ok:
        if before == after:
            return True, f"yt-dlp уже последней версии ({after})."
        return True, f"yt-dlp обновлён: {before} → {after}."
    return False, f"Не получилось обновить yt-dlp. Сейчас версия {after}. {_tail(output)}"


def _run_pip_update(timeout: int) -> tuple[bool, str]:
    base = [
        sys.executable, "-m", "pip", "install", "-U", "--disable-pip-version-check",
        "--no-input", "yt-dlp",
    ]
    outputs: list[str] = []
    for extra in ([], ["--user"]):
        try:
            result = subprocess.run(
                base + extra, capture_output=True, text=True, timeout=timeout, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            outputs.append(str(exc))
            continue
        outputs.append((result.stderr or "") + (result.stdout or ""))
        if result.returncode == 0:
            return True, ""
    log.warning("pip update yt-dlp failed: %s", _tail(" ".join(outputs)))
    return False, " ".join(outputs)
