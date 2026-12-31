from __future__ import annotations

import asyncio
import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import UnsupportedError

from services.cache import TTLCache
from utils.links import detect_platform, is_video_with_playlist, platform_from_extractor

log = logging.getLogger(__name__)

MAX_PLAYLIST_ITEMS = 10
# Качества, которые показываем в карточке (по убыванию). «Лучшее» и «Авто» доступны всегда.
VIDEO_HEIGHTS: dict[str, int] = {"360": 360, "480": 480, "720": 720, "1080": 1080}
QUALITY_ORDER: tuple[str, ...] = ("1080", "720", "480", "360")
AUDIO_FORMATS: tuple[str, ...] = ("m4a", "mp3")
ALL_QUALITIES: tuple[str, ...] = ("best", "auto", *QUALITY_ORDER)
# JS-рантаймы для решения n-challenge YouTube (первый найденный в PATH).
JS_RUNTIME_CANDIDATES: tuple[str, ...] = ("node", "bun", "deno")
# Клиенты YouTube для перебора: сначала стандартный набор yt-dlp, потом по одному.
YOUTUBE_CLIENTS: tuple[str | None, ...] = (None, "android", "ios", "web_safari", "tv", "android_vr")
# Ошибки, из-за которых другой player_client уже не поможет.
PERMANENT_ERROR_MARKERS: tuple[str, ...] = (
    "private video",
    "is private",
    "members-only",
    "join this channel",
    "video unavailable",
    "has been removed",
    "does not exist",
    "not available in your country",
    "not available in your region",
    "unsupported url",
    "age-restricted",
    "confirm your age",
    "live event",
    "is live",
    "premieres in",
    "will begin",
)

_SKIP_SUFFIXES = {
    ".part", ".ytdl", ".temp", ".jpg", ".jpeg", ".png", ".webp",
    ".json", ".description", ".vtt", ".srt",
}


class YtdlpError(Exception):
    """Ошибка yt-dlp: ключ текста для i18n, подробности для логов."""

    def __init__(self, key: str, detail: str = "", *, retryable: bool = False) -> None:
        super().__init__(detail or key)
        self.key = key
        self.detail = detail
        self.retryable = retryable


class DownloadCancelledByUser(Exception):
    """Загрузку остановил пользователь кнопкой «Отмена»."""


class QualityUnavailable(Exception):
    """У видео нет выбранного качества."""


class _QuietLogger:
    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        log.debug("yt-dlp: %s", msg)

    def error(self, msg: str) -> None:
        log.debug("yt-dlp error: %s", msg)


@dataclass(frozen=True)
class FormatSpec:
    kind: str  # video | audio
    quality: str  # best | 1080 | 720 | 480 | 360 | m4a | mp3
    selector: str
    audio_codec: str | None = None
    container: str = "mp4"


@dataclass(frozen=True)
class PlaylistEntry:
    url: str
    title: str


@dataclass(frozen=True)
class MediaItem:
    """Один файл фото-поста или карусели: прямая ссылка и тип."""

    url: str
    kind: str  # "photo" | "video"
    headers: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class MediaInfo:
    url: str
    title: str
    duration: int | None
    thumbnail: str | None
    uploader: str | None
    platform: str = "Другая платформа"
    is_playlist: bool = False
    entries: tuple[PlaylistEntry, ...] = ()
    playlist_total: int | None = None
    truncated: bool = False
    qualities: tuple[str, ...] = ("best",)
    has_video: bool = True
    extractor: str | None = None
    size_hints: dict[str, int | None] = field(default_factory=dict)
    items: tuple[MediaItem, ...] = ()
    is_gallery: bool = False


# --- выбор формата ---


def build_format(kind: str, quality: str) -> FormatSpec:
    if kind == "video":
        if quality == "best":
            return FormatSpec("video", "best", "bestvideo+bestaudio/best")
        if quality in VIDEO_HEIGHTS:
            height = VIDEO_HEIGHTS[quality]
            selector = (
                f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/"
                f"bestvideo[height<={height}]+bestaudio/best[height<={height}]/best"
            )
            return FormatSpec("video", quality, selector)
        raise ValueError(f"Неизвестное качество видео: {quality}")
    if kind == "audio":
        if quality == "mp3":
            return FormatSpec("audio", "mp3", "bestaudio/best", audio_codec="mp3", container="mp3")
        if quality == "m4a":
            return FormatSpec("audio", "m4a", "bestaudio[ext=m4a]/bestaudio/best", audio_codec="m4a", container="m4a")
        raise ValueError(f"Неизвестный формат звука: {quality}")
    raise ValueError(f"Неизвестный тип: {kind}")


def resolve_preferences(kind: str, quality: str, prefs: Any) -> tuple[str, str]:
    """Что качать для «Авто» и для меню «Скачать видео/аудио».

    Возвращает (kind, quality). Учитывает настройки пользователя.
    """
    pref_quality = getattr(prefs, "pref_quality", "auto") or "auto"
    pref_format = getattr(prefs, "pref_format", "mp4") or "mp4"
    if kind == "audio":
        fmt = "mp3" if pref_format == "mp3" else "m4a"
        return "audio", fmt
    if quality == "audio":
        return "audio", ("mp3" if pref_format == "mp3" else "m4a")
    if quality != "auto":
        return "video", quality
    if pref_quality == "auto":
        return "video", "best"
    if pref_quality in VIDEO_HEIGHTS:
        return "video", pref_quality
    return "video", "best"


def candidate_specs(kind: str, quality: str) -> list[FormatSpec]:
    """Цепочка форматов: сначала выбранный, потом варианты поменьше."""
    primary = build_format(kind, quality)
    extras: list[tuple[str, str]] = []
    if kind == "audio":
        if quality == "mp3":
            extras = [("audio", "m4a")]
    else:
        if quality == "best":
            lower = list(QUALITY_ORDER)
        else:
            height = VIDEO_HEIGHTS[quality]
            lower = [q for q in QUALITY_ORDER if VIDEO_HEIGHTS[q] < height]
        extras = [("video", q) for q in lower]
        extras += [("audio", "m4a"), ("audio", "mp3")]
    return [primary, *(build_format(k, q) for k, q in extras)]


def spec_label(spec: FormatSpec) -> str:
    if spec.kind == "audio":
        return spec.quality.upper()
    if spec.kind == "photo":
        return "Фото/видео"
    if spec.quality == "best":
        return "Лучшее"
    return f"{spec.quality}p"


def format_name(spec: FormatSpec) -> str:
    """Формат файла для статистики: mp4, mp3, m4a, jpg."""
    if spec.kind == "audio":
        return spec.audio_codec or "m4a"
    if spec.kind == "photo":
        return "jpg"
    return "mp4"


def is_quality_available(info: MediaInfo, quality: str) -> bool:
    if info.is_gallery:
        return quality in ("best", "auto", "gallery")
    if quality in ("auto", "best"):
        return info.has_video
    if quality in ("m4a", "mp3", "audio"):
        return True
    return quality in info.qualities


# --- оценка размера по метаданным ---


def _size_of(fmt: dict[str, Any]) -> int | None:
    value = fmt.get("filesize") or fmt.get("filesize_approx")
    if isinstance(value, (int, float)) and value > 0:
        return int(value)
    return None


def estimate_size(info: dict[str, Any] | None) -> int | None:
    """Оценка размера файла по данным yt-dlp."""
    if not info:
        return None
    requested = info.get("requested_downloads")
    if isinstance(requested, list) and requested:
        total = 0
        for entry in requested:
            if not isinstance(entry, dict):
                return None
            size = _size_of(entry)
            if size is None:
                return None
            total += size
        return total or None
    return _size_of(info)


def _best_audio_format(formats: list[dict[str, Any]]) -> dict[str, Any] | None:
    audio = [
        f for f in formats
        if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")
    ]
    if not audio:
        return None
    with_size = [f for f in audio if _size_of(f)]
    pool = with_size or audio
    return max(pool, key=lambda f: int(f.get("abr") or 0) or _size_of(f) or 0)


def _size_hints(formats: list[dict[str, Any]]) -> dict[str, int | None]:
    hints: dict[str, int | None] = {}
    video_formats = [
        f for f in formats if f.get("vcodec") not in (None, "none") and f.get("height")
    ]
    audio_fmt = _best_audio_format(formats)
    audio_size = _size_of(audio_fmt) if audio_fmt else None

    def video_size(limit: int | None) -> int | None:
        candidates = [
            f for f in video_formats if limit is None or int(f.get("height") or 0) <= limit
        ]
        if not candidates:
            return None
        with_size = [f for f in candidates if _size_of(f)]
        if not with_size:
            return None
        best = max(with_size, key=lambda f: (int(f.get("height") or 0), _size_of(f) or 0))
        v_size = _size_of(best)
        if v_size is None:
            return None
        if best.get("acodec") not in (None, "none"):
            return v_size
        if audio_size is None:
            return None
        return v_size + audio_size

    hints["best"] = video_size(None)
    for q, height in VIDEO_HEIGHTS.items():
        hints[q] = video_size(height)
    audio_guess = audio_size
    if audio_guess is None:
        # видео со звуком одной дорожкой: оценим как примерно 10% от видео
        best_video = video_size(None)
        audio_guess = int(best_video * 0.08) if best_video else None
    hints["m4a"] = audio_guess
    hints["mp3"] = int(audio_guess * 1.05) if audio_guess else None
    hints["audio"] = audio_guess
    return hints


def available_qualities(formats: list[dict[str, Any]]) -> tuple[str, ...]:
    """Только реально доступные качества: «Лучшее» + те ступени, что есть у видео."""
    heights = sorted(
        {
            int(f.get("height") or 0)
            for f in formats
            if f.get("vcodec") not in (None, "none") and f.get("height")
        }
    )
    if not heights:
        return ()
    qualities = ["best"]
    for q in QUALITY_ORDER:
        target = int(q)
        if any(target * 0.9 <= h <= target for h in heights):
            qualities.append(q)
    return tuple(qualities)


# --- ошибки ---


def map_error(exc: BaseException) -> tuple[str, bool]:
    """Возвращает (ключ текста для пользователя, можно ли повторить попытку)."""
    if isinstance(exc, YtdlpError):
        return exc.key, exc.retryable
    text = str(exc).lower()
    if isinstance(exc, UnsupportedError) or "unsupported url" in text:
        return "unsupported", False
    if (
        "private video" in text
        or "is private" in text
        or "members-only" in text
        or "join this channel" in text
        or "this video is only available to" in text
    ):
        return "private", False
    if (
        "not available in your country" in text
        or "not available in your region" in text
        or "in your country" in text
        or "geo restricted" in text
        or "geo-restricted" in text
        or "from your location" in text
    ):
        return "geo", False
    if "age-restricted" in text or "confirm your age" in text or ("age" in text and "restricted" in text):
        return "age", False
    if "not a bot" in text or (
        "youtube" in text and ("sign in" in text or "login required" in text or "cookies" in text)
    ):
        return "youtube_login", False
    if "sign in" in text or "login required" in text or "cookies" in text:
        return "login", False
    if "live event" in text or "is live" in text or "premieres in" in text or "will begin" in text:
        return "live", False
    if "ffmpeg" in text or "postprocessing" in text or "conversion" in text:
        return "convert_failed", False
    if (
        "video unavailable" in text
        or "has been removed" in text
        or "does not exist" in text
        or "404" in text
        or "not found" in text
        or "deleted" in text
    ):
        return "unavailable", False
    retryable = any(
        marker in text
        for marker in ("timed out", "timeout", "connection", "temporarily", "rate limit", "http error 5", "429", "503")
    )
    return "download_failed", retryable


def _is_youtube_url(url: str) -> bool:
    return detect_platform(url) == "YouTube"


def should_rotate_client(exc: BaseException) -> bool:
    """Стоит ли пробовать другой player_client после этой ошибки."""
    text = str(exc).lower()
    return not any(marker in text for marker in PERMANENT_ERROR_MARKERS)


def _is_auth_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "not a bot" in text or "sign in" in text or "cookies" in text or "login required" in text


def _pick_rotation_error(errors: list[BaseException]) -> BaseException:
    """Если все клиенты упали, показываем ошибку входа, а не «формат недоступен»."""
    for error in errors:
        if _is_auth_error(error):
            return error
    return errors[-1]


# --- разбор информации ---


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    return None


def _entry_url(entry: dict[str, Any]) -> str | None:
    for key in ("webpage_url", "url"):
        value = entry.get(key)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value
    entry_id = entry.get("id")
    ie_key = str(entry.get("ie_key") or "").lower()
    if isinstance(entry_id, str) and entry_id and "youtube" in ie_key and "/" not in entry_id:
        return f"https://www.youtube.com/watch?v={entry_id}"
    return None


def parse_info(url: str, info: dict[str, Any]) -> MediaInfo:
    extractor = info.get("extractor_key") or info.get("extractor")
    platform = platform_from_extractor(extractor, url)
    kind = info.get("_type")
    if kind in ("playlist", "multi_video") or info.get("entries") is not None:
        raw_entries = info.get("entries") or []
        entries: list[PlaylistEntry] = []
        truncated = False
        for entry in raw_entries:
            if not isinstance(entry, dict):
                continue
            if len(entries) >= MAX_PLAYLIST_ITEMS:
                truncated = True
                break
            entry_url = _entry_url(entry)
            if not entry_url:
                continue
            entries.append(PlaylistEntry(url=entry_url, title=str(entry.get("title") or "Без названия")))
        total = _as_int(info.get("playlist_count"))
        if total is not None and total > MAX_PLAYLIST_ITEMS:
            truncated = True
        thumbnail = _best_thumbnail_url(info.get("thumbnails")) or info.get("thumbnail")
        if not isinstance(thumbnail, str):
            thumbnail = None
        return MediaInfo(
            url=url,
            title=str(info.get("title") or "Плейлист"),
            duration=None,
            thumbnail=thumbnail if isinstance(thumbnail, str) else None,
            uploader=info.get("uploader") or info.get("channel"),
            platform=platform,
            is_playlist=True,
            entries=tuple(entries),
            playlist_total=total,
            truncated=truncated,
            qualities=("best", "auto"),
            has_video=True,
            extractor=str(extractor) if extractor else None,
        )
    formats = [f for f in (info.get("formats") or []) if isinstance(f, dict)]
    qualities = available_qualities(formats)
    # Видео есть, если у формата не указано явно, что это только звук.
    # Так работает и разбор ссылок на прямые файлы без высоты кадра.
    has_video = bool(qualities) or not formats or any(f.get("vcodec") != "none" for f in formats)
    hints = _size_hints(formats) if formats else {}
    thumbnail = _best_thumbnail_url(info.get("thumbnails")) or info.get("thumbnail")
    if not isinstance(thumbnail, str):
        thumbnail = None
    return MediaInfo(
        url=str(info.get("webpage_url") or url),
        title=str(info.get("title") or "Без названия"),
        duration=_as_int(info.get("duration")),
        thumbnail=thumbnail if isinstance(thumbnail, str) else None,
        uploader=info.get("uploader") or info.get("channel"),
        platform=platform,
        qualities=qualities if qualities else ("best",),
        has_video=has_video,
        extractor=str(extractor) if extractor else None,
        size_hints=hints,
    )


def _result_path(info: Any) -> Path | None:
    if not isinstance(info, dict):
        return None
    requested = info.get("requested_downloads")
    if isinstance(requested, list):
        for item in requested:
            if not isinstance(item, dict):
                continue
            filepath = item.get("filepath") or item.get("_filename")
            if isinstance(filepath, str) and Path(filepath).is_file():
                return Path(filepath)
    return None


def pick_result_file(directory: Path) -> Path | None:
    best: Path | None = None
    best_size = -1
    for path in directory.iterdir():
        if not path.is_file():
            continue
        if path.suffix.lower() in _SKIP_SUFFIXES or path.name.endswith(".part"):
            continue
        size = path.stat().st_size
        if size > best_size:
            best, best_size = path, size
    return best


# --- фото-посты и карусели ---

_IG_REFERER = (("Referer", "https://www.instagram.com/"),)
_TT_REFERER = (("Referer", "https://www.tiktok.com/"),)


def _is_tiktok_photo(url: str) -> bool:
    return "/photo/" in url


def _clean_headers(raw: Any, fallback: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    if isinstance(raw, dict) and raw:
        return tuple((str(k), str(v)) for k, v in raw.items())
    return fallback


def _thumbnail_area(url: str, item: dict[str, Any]) -> int:
    """Оценка размера превью: сначала явные width/height, иначе разбор URL.

    Instagram отдаёт thumbnails без width/height, но размер закодирован в stp
    (например s640x640). Без этого выбирали самую маленькую картинку (150x150).
    """
    width = _as_int(item.get("width")) or 0
    height = _as_int(item.get("height")) or 0
    if width and height:
        return width * height
    match = re.search(r"s(\d+)x(\d+)", url)
    if match:
        return int(match.group(1)) * int(match.group(2))
    match = re.search(r"(\d+)x(\d+)", url)
    if match:
        return int(match.group(1)) * int(match.group(2))
    return 0


def _best_thumbnail_url(thumbnails: Any) -> str | None:
    if isinstance(thumbnails, str):
        return thumbnails if thumbnails.startswith(("http://", "https://")) else None
    candidates = [t for t in (thumbnails or []) if isinstance(t, dict) and isinstance(t.get("url"), str)]
    if not candidates:
        return None

    def key(item: dict[str, Any]) -> tuple[int, int]:
        url = str(item.get("url"))
        return _thumbnail_area(url, item), len(url)

    return max(candidates, key=key)["url"]


def _first_url(node: Any) -> str | None:
    if isinstance(node, str):
        return node if node.startswith(("http://", "https://")) else None
    if isinstance(node, dict):
        for key in ("url_list", "urlList", "url"):
            found = _first_url(node.get(key))
            if found:
                return found
        # urlList у TikTok — dict вида {"0": "https://..."}
        for value in node.values():
            found = _first_url(value)
            if found:
                return found
    if isinstance(node, list):
        for item in node:
            found = _first_url(item)
            if found:
                return found
    return None


def _gallery_info(
    *,
    url: str,
    platform: str,
    extractor: str,
    title: str,
    uploader: str | None,
    items: list[MediaItem],
    thumbnail: str | None = None,
) -> MediaInfo | None:
    if not items:
        return None
    first_photo = next((item.url for item in items if item.kind == "photo"), None)
    return MediaInfo(
        url=url,
        title=title or "Без названия",
        duration=None,
        thumbnail=thumbnail or first_photo,
        uploader=uploader,
        platform=platform,
        qualities=("best",),
        has_video=any(item.kind == "video" for item in items),
        extractor=extractor,
        items=tuple(items),
        is_gallery=True,
    )


def _instagram_gallery(url: str, opts: dict[str, Any]) -> MediaInfo | None:
    """Фото-пост или карусель Instagram. yt-dlp умеет только видео, поэтому
    берём сырые данные поста и достаём картинки из thumbnails."""
    try:
        from yt_dlp.extractor.instagram import InstagramIE
    except Exception:  # noqa: BLE001
        return None
    gopts = dict(opts)
    gopts.pop("format", None)
    try:
        if _curl_cffi_impersonation_available():
            from yt_dlp.networking.impersonate import ImpersonateTarget

            gopts["impersonate"] = ImpersonateTarget.from_str("chrome")
        with yt_dlp.YoutubeDL(gopts) as ydl:
            ie = InstagramIE(ydl)
            ie._real_initialize()
            raw = ie._real_extract(url)
    except Exception as exc:  # noqa: BLE001 — просто не поддерживаем этот пост
        log.debug("Instagram фото-пост не разобран: %s", exc)
        return None
    if not isinstance(raw, dict):
        return None
    entries = raw.get("entries")
    if not isinstance(entries, list):
        entries = [raw]
    items: list[MediaItem] = []
    first_thumb: str | None = None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        headers = _clean_headers(entry.get("http_headers"), _IG_REFERER)
        thumb = _best_thumbnail_url(entry.get("thumbnails")) or _best_thumbnail_url(entry.get("thumbnail"))
        formats = [f for f in (entry.get("formats") or []) if isinstance(f, dict) and f.get("url")]
        if formats:
            best = max(
                formats,
                key=lambda f: (
                    _as_int(f.get("height")) or 0,
                    _as_int(f.get("width")) or 0,
                    float(f.get("tbr") or 0),
                ),
            )
            items.append(MediaItem(str(best["url"]), "video", headers))
            if first_thumb is None:
                first_thumb = thumb
        elif thumb:
            items.append(MediaItem(thumb, "photo", headers))
            if first_thumb is None:
                first_thumb = thumb
    uploader = raw.get("channel") or raw.get("uploader")
    return _gallery_info(
        url=url,
        platform="Instagram",
        extractor="Instagram",
        title=str(raw.get("title") or "Instagram"),
        uploader=str(uploader) if uploader else None,
        items=items,
        thumbnail=first_thumb,
    )


def _tiktok_gallery(url: str, opts: dict[str, Any]) -> MediaInfo | None:
    """Фото-пост TikTok: yt-dlp не поддерживает /photo/, но те же данные
    доступны по ссылке /video/ — оттуда берём imagePost."""
    try:
        from yt_dlp.extractor.tiktok import TikTokIE
    except Exception:  # noqa: BLE001
        return None
    match = re.search(r"/(?:photo|video)/(\d+)", url)
    if not match:
        return None
    video_id = match.group(1)
    video_url = url.replace("/photo/", "/video/")
    gopts = dict(opts)
    gopts.pop("format", None)
    gopts.pop("extract_flat", None)
    try:
        with yt_dlp.YoutubeDL(gopts) as ydl:
            ie = TikTokIE(ydl)
            data, status = ie._extract_web_data_and_status(video_url, video_id)
    except Exception as exc:  # noqa: BLE001
        log.debug("TikTok фото-пост не разобран: %s", exc)
        return None
    if not isinstance(data, dict) or status not in (0, None):
        return None
    image_post = data.get("imagePost") or data.get("image_post_info")
    if not isinstance(image_post, dict):
        return None
    images: list[MediaItem] = []
    for image in image_post.get("images") or []:
        if not isinstance(image, dict):
            continue
        photo_url = _first_url(image)
        if photo_url:
            images.append(MediaItem(photo_url, "photo", _TT_REFERER))
    author = data.get("author")
    uploader = None
    if isinstance(author, dict):
        uploader = author.get("nickname") or author.get("uniqueId")
    title = data.get("desc") or image_post.get("title") or "TikTok"
    return _gallery_info(
        url=url,
        platform="TikTok",
        extractor="TikTok",
        title=str(title),
        uploader=str(uploader) if uploader else None,
        items=images,
    )


def _curl_cffi_impersonation_available() -> bool:
    """Проверяет, поддерживает ли установленный yt-dlp impersonation через curl_cffi.

    Сам по себе модуль curl_cffi может быть установлен, но yt-dlp поддерживает
    только определённые версии (0.5.10 и 0.10.x–0.17.x). Если версия новее,
    обработчик curl_cffi не регистрируется и impersonate недоступен: в этом
    случае включать его нельзя, иначе yt-dlp упадёт с ошибкой
    «Impersonate target is not available».
    """
    try:
        import importlib.util

        if importlib.util.find_spec("curl_cffi") is None:
            return False
        # Импорт модуля yt-dlp, который регистрирует обработчик curl_cffi.
        # При несовместимой версии curl_cffi он бросает ImportError.
        from yt_dlp.networking import _curlcffi  # noqa: F401
    except Exception:  # noqa: BLE001 — любая ошибка значит «недоступно»
        return False
    return True


# --- сервис ---


class YtdlpService:
    def __init__(
        self,
        temp_dir: Path,
        socket_timeout: int = 30,
        cache_ttl: float = 600.0,
        cookies_file: Path | None = None,
    ) -> None:
        self.temp_dir = temp_dir
        self.socket_timeout = socket_timeout
        self.cookies_file = cookies_file
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self._info_cache: TTLCache[MediaInfo] = TTLCache(ttl_seconds=cache_ttl, max_items=200)
        self._size_cache: TTLCache[int | None] = TTLCache(ttl_seconds=cache_ttl, max_items=400)

    def _base_opts(self) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "socket_timeout": self.socket_timeout,
            "logger": _QuietLogger(),
        }
        # Без JS-рантайма yt-dlp не решит n-challenge YouTube и вернёт только
        # storyboard-картинки («Requested format is not available»).
        for runtime in JS_RUNTIME_CANDIDATES:
            if shutil.which(runtime):
                opts["js_runtimes"] = {runtime: {}}
                break
        # curl_cffi включает маскировку браузера: без неё Instagram не отдаёт
        # фото-посты и карусели без входа в аккаунт. Включаем только если
        # установленная версия curl_cffi реально поддерживается yt-dlp.
        if _curl_cffi_impersonation_available():
            try:
                from yt_dlp.networking.impersonate import ImpersonateTarget

                opts["impersonate"] = ImpersonateTarget.from_str("chrome")
            except Exception:  # noqa: BLE001
                pass
        # Файл cookies читается на каждый запрос: загрузка и удаление в админке
        # работают без перезапуска пула загрузчика.
        cookies = self.cookies_file
        if cookies is not None:
            try:
                if cookies.is_file() and cookies.stat().st_size > 0:
                    opts["cookiefile"] = str(cookies)
            except OSError:
                pass
        return opts

    def _extract(self, url: str, opts: dict[str, Any], *, download: bool) -> Any:
        """Извлекает информацию. Для YouTube перебирает player_client, пока не получится."""
        clients: tuple[str | None, ...] = YOUTUBE_CLIENTS if _is_youtube_url(url) else (None,)
        errors: list[BaseException] = []
        for index, client in enumerate(clients):
            attempt_opts = dict(opts)
            if client is not None:
                attempt_opts["extractor_args"] = {"youtube": {"player_client": [client]}}
            try:
                with yt_dlp.YoutubeDL(attempt_opts) as ydl:
                    return ydl.extract_info(url, download=download)
            except Exception as exc:
                errors.append(exc)
                log.debug("yt-dlp клиент %s не сработал: %s", client or "default", exc)
                if not should_rotate_client(exc) or index == len(clients) - 1:
                    break
        raise _pick_rotation_error(errors)

    def _wrap(self, exc: BaseException) -> YtdlpError:
        key, retryable = map_error(exc)
        return YtdlpError(key, detail=f"{type(exc).__name__}: {exc}", retryable=retryable)

    async def fetch_info(self, url: str) -> MediaInfo:
        # Не берём MediaInfo из кэша: подсказки размера должны обновляться
        # при каждом показе карточки, даже если ссылку прислали повторно.
        return await asyncio.to_thread(self.fetch_info_sync, url)

    def fetch_info_sync(self, url: str) -> MediaInfo:
        opts = self._base_opts()
        opts.update(
            {
                "skip_download": True,
                "extract_flat": "in_playlist",
                "noplaylist": is_video_with_playlist(url),
                "ignoreerrors": False,
            }
        )
        if detect_platform(url) == "TikTok" and _is_tiktok_photo(url):
            gallery = self._extract_gallery(url, opts)
            if gallery is not None:
                return gallery
        try:
            info = self._extract(url, opts, download=False)
        except Exception as exc:
            gallery = self._extract_gallery(url, opts)
            if gallery is not None:
                return gallery
            raise self._wrap(exc) from exc
        if not isinstance(info, dict):
            raise YtdlpError("unsupported", "empty info")
        parsed = parse_info(url, info)
        # TikTok отдаёт у фото-постов только дорожку звука: достаём картинки.
        if parsed.platform == "TikTok" and not parsed.has_video:
            gallery = self._extract_gallery(url, opts)
            if gallery is not None:
                return gallery
        return parsed

    # --- фото-посты и карусели (Instagram, TikTok) ---

    def _extract_gallery(self, url: str, opts: dict[str, Any]) -> MediaInfo | None:
        platform = detect_platform(url)
        if platform == "Instagram":
            return _instagram_gallery(url, opts)
        if platform == "TikTok":
            return _tiktok_gallery(url, opts)
        return None

    async def estimate(self, url: str, spec: FormatSpec) -> int | None:
        key = f"{url}|{spec.kind}|{spec.quality}"
        cached = self._size_cache.get(key)
        if cached is not None:
            return cached
        size = await asyncio.to_thread(self.estimate_sync, url, spec)
        self._size_cache.set(key, size)
        return size

    def estimate_sync(self, url: str, spec: FormatSpec) -> int | None:
        opts = self._base_opts()
        opts.update({"skip_download": True, "noplaylist": True, "format": spec.selector})
        try:
            info = self._extract(url, opts, download=False)
        except Exception as exc:
            raise self._wrap(exc) from exc
        if not isinstance(info, dict):
            return None
        return estimate_size(info)

    async def download(self, url: str, spec: FormatSpec, dest_dir: Path, progress: Any) -> Path | None:
        return await asyncio.to_thread(self.download_sync, url, spec, dest_dir, progress)

    def download_sync(self, url: str, spec: FormatSpec, dest_dir: Path, progress: Any) -> Path | None:
        dest_dir.mkdir(parents=True, exist_ok=True)
        opts = self._base_opts()
        opts.update(
            {
                "format": spec.selector,
                "paths": {"home": str(dest_dir), "temp": str(dest_dir)},
                "outtmpl": {"default": "%(id).80s.%(ext)s"},
                "noplaylist": True,
                "restrictfilenames": True,
                "windowsfilenames": True,
                "overwrites": True,
                "retries": 2,
                "fragment_retries": 2,
                "progress_hooks": [progress.hook],
                "postprocessor_hooks": [progress.postprocessor_hook],
                "ignoreerrors": False,
            }
        )
        if spec.kind == "video":
            opts["merge_output_format"] = "mp4"
        if spec.kind == "audio" and spec.audio_codec:
            opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": spec.audio_codec,
                    "preferredquality": "192",
                }
            ]
        try:
            info = self._extract(url, opts, download=True)
        except Exception as exc:
            if progress.cancelled:
                raise DownloadCancelledByUser from exc
            raise self._wrap(exc) from exc
        if progress.cancelled:
            raise DownloadCancelledByUser
        return _result_path(info) or pick_result_file(dest_dir)
