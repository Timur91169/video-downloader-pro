from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent


class ConfigError(RuntimeError):
    """Ошибка в настройках окружения."""


def parse_id_set(raw: str | None) -> frozenset[int]:
    if not raw:
        return frozenset()
    ids: set[int] = set()
    for chunk in raw.replace(";", ",").replace(" ", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            ids.add(int(chunk))
        except ValueError:
            continue
    return frozenset(ids)


def _bool(value: str | None, default: bool) -> bool:
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "да"}


def _int(value: str | None, default: int, minimum: int = 0, maximum: int | None = None) -> int:
    if value is None or not value.strip():
        return default
    try:
        result = max(minimum, int(value))
    except ValueError:
        return default
    return min(result, maximum) if maximum is not None else result


def _float(value: str | None, default: float, minimum: float = 0.0) -> float:
    if value is None or not value.strip():
        return default
    try:
        return max(minimum, float(value))
    except ValueError:
        return default


def _path(value: str | None, default: str) -> Path:
    raw = (value or "").strip() or default
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


@dataclass(frozen=True)
class Settings:
    bot_token: str
    owner_id: int
    admin_ids: frozenset[int]
    db_path: Path
    temp_dir: Path
    log_file: Path
    log_level: str
    daily_limit: int
    max_file_size_mb: int
    max_tasks_per_user: int
    max_global_tasks: int
    cooldown_seconds: float
    download_timeout_seconds: int
    meta_timeout_seconds: int
    socket_timeout: int
    ytdlp_cookies_file: Path
    auto_update_ytdlp: bool
    timezone: str
    cleanup_interval_seconds: int
    stale_file_seconds: int
    temp_max_mb: int
    broadcast_delay_seconds: float
    rate_limit_count: int
    rate_limit_window_seconds: int
    restart_interval_seconds: int
    restart_after_ytdlp_update: bool


def load_settings(env_file: str | Path | None = None) -> Settings:
    load_dotenv(env_file if env_file is not None else BASE_DIR / ".env")

    token = (os.getenv("BOT_TOKEN") or "").strip()
    if not token:
        raise ConfigError(
            "BOT_TOKEN не задан. Скопируй .env.example в .env и вставь токен от @BotFather."
        )

    admin_ids = parse_id_set(os.getenv("ADMIN_IDS"))
    owner_raw = (os.getenv("OWNER_ID") or "").strip()
    owner_id: int | None = None
    if owner_raw:
        try:
            owner_id = int(owner_raw)
        except ValueError as exc:
            raise ConfigError("OWNER_ID должен быть числом (Telegram ID владельца).") from exc
    elif admin_ids:
        owner_id = min(admin_ids)
    if owner_id is None:
        raise ConfigError("OWNER_ID не задан. Укажи свой Telegram ID в .env.")

    extra_admins = frozenset(admin_ids - {owner_id})
    max_size = _int(os.getenv("MAX_FILE_SIZE_MB"), 50, minimum=1, maximum=50)

    return Settings(
        bot_token=token,
        owner_id=owner_id,
        admin_ids=extra_admins,
        db_path=_path(os.getenv("DB_PATH"), "data/bot.db"),
        temp_dir=_path(os.getenv("TEMP_DIR"), "temp"),
        log_file=_path(os.getenv("LOG_FILE"), "logs/bot.log"),
        log_level=(os.getenv("LOG_LEVEL") or "INFO").strip().upper(),
        daily_limit=_int(os.getenv("DAILY_LIMIT"), 10, minimum=0),
        max_file_size_mb=max_size,
        max_tasks_per_user=_int(os.getenv("MAX_TASKS_PER_USER"), 2, minimum=1, maximum=10),
        max_global_tasks=_int(os.getenv("MAX_GLOBAL_TASKS"), 3, minimum=1, maximum=50),
        cooldown_seconds=_float(os.getenv("COOLDOWN_SECONDS"), 5.0, minimum=0.0),
        download_timeout_seconds=_int(os.getenv("DOWNLOAD_TIMEOUT_SECONDS"), 600, minimum=30),
        meta_timeout_seconds=_int(os.getenv("META_TIMEOUT_SECONDS"), 60, minimum=10),
        socket_timeout=_int(os.getenv("SOCKET_TIMEOUT_SECONDS"), 30, minimum=5),
        ytdlp_cookies_file=_path(os.getenv("YTDLP_COOKIES_FILE"), "cookies.txt"),
        auto_update_ytdlp=_bool(os.getenv("AUTO_UPDATE_YTDLP"), True),
        timezone=(os.getenv("TIMEZONE") or "Europe/Moscow").strip() or "Europe/Moscow",
        cleanup_interval_seconds=_int(os.getenv("CLEANUP_INTERVAL_SECONDS"), 600, minimum=30),
        stale_file_seconds=_int(os.getenv("STALE_FILE_SECONDS"), 1800, minimum=60),
        temp_max_mb=_int(os.getenv("TEMP_MAX_MB"), 1024, minimum=64),
        broadcast_delay_seconds=_float(os.getenv("BROADCAST_DELAY_SECONDS"), 0.05, minimum=0.0),
        rate_limit_count=_int(os.getenv("RATE_LIMIT_COUNT"), 20, minimum=1),
        rate_limit_window_seconds=_int(os.getenv("RATE_LIMIT_WINDOW_SECONDS"), 60, minimum=5),
        restart_interval_seconds=_int(os.getenv("RESTART_INTERVAL_SECONDS"), 0, minimum=0),
        restart_after_ytdlp_update=_bool(os.getenv("RESTART_AFTER_YTDLP_UPDATE"), True),
    )
