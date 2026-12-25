"""Скачивание картинок и файлов карусели по прямой ссылке (без yt-dlp)."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from urllib.parse import urljoin

from curl_cffi import requests as curl_requests

from utils.ssrf import UrlBlocked, ensure_safe_url

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
MAX_REDIRECTS = 3
REDIRECT_STATUSES = {301, 302, 303, 307, 308}


class MediaTooLarge(Exception):
    """Файл больше лимита."""


class MediaDownloadError(Exception):
    """Не удалось скачать файл по ссылке."""


def _looks_like_photo(data: bytes) -> bool:
    return data.startswith(b"\xff\xd8\xff") or data.startswith(b"\x89PNG\r\n\x1a\n")


def _sniff_ext(data: bytes, kind: str) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 8 and data[4:8] in {b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"}:
        return "mp4" if kind == "video" else "jpg"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "webm" if kind == "video" else None
    return None


def _sync_get(url: str, headers: dict[str, str], max_bytes: int, timeout: float) -> tuple[int, str | None, str, bytes]:
    """Один GET через curl_cffi (TLS как у Chrome: TikTok CDN режет обычные клиенты)."""
    with (
        curl_requests.Session(impersonate="chrome") as session,
        session.stream("GET", url, headers=headers, timeout=timeout, allow_redirects=False) as resp,
    ):
            if resp.status_code in REDIRECT_STATUSES:
                return resp.status_code, resp.headers.get("location"), "", b""
            if resp.status_code != 200:
                raise MediaDownloadError(f"HTTP {resp.status_code}")
            content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
            length = resp.headers.get("content-length")
            if length and length.isdigit() and int(length) > max_bytes:
                raise MediaTooLarge("слишком большой файл")
            body = bytearray()
            for chunk in resp.iter_content(65536):
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise MediaTooLarge("слишком большой файл")
            return resp.status_code, None, content_type, bytes(body)


async def fetch_url_bytes(
    url: str,
    *,
    headers: tuple[tuple[str, str], ...] = (),
    max_bytes: int,
    timeout: float = 30.0,
) -> tuple[str, bytes]:
    """Скачивает ссылку в память. Проверяет SSRF на каждом редиректе и лимит размера."""
    current = url
    hdrs = {"User-Agent": USER_AGENT, **dict(headers)}
    for _ in range(MAX_REDIRECTS + 1):
        current = await ensure_safe_url(current, follow_redirects=False)
        try:
            status, location, content_type, data = await asyncio.to_thread(
                _sync_get, current, hdrs, max_bytes, timeout
            )
        except (UrlBlocked, MediaTooLarge, MediaDownloadError):
            raise
        except Exception as exc:  # noqa: BLE001
            raise MediaDownloadError(f"{type(exc).__name__}: {exc}") from exc
        if status in REDIRECT_STATUSES:
            if not location:
                raise MediaDownloadError("редирект без адреса")
            current = urljoin(current, location.strip())
            continue
        return content_type, data
    raise MediaDownloadError("слишком много редиректов")


async def fetch_preview(url: str, max_bytes: int = 5 * 1024 * 1024) -> bytes | None:
    """Байты обложки для карточки. Возвращает None, если скачать нельзя."""
    if not url:
        return None
    try:
        _content_type, data = await fetch_url_bytes(url, max_bytes=max_bytes, timeout=15.0)
    except Exception:  # noqa: BLE001 — без превью карточка уйдёт текстом
        return None
    if not _looks_like_photo(data):
        return None
    return data


async def download_media_item(
    url: str,
    *,
    kind: str,
    headers: tuple[tuple[str, str], ...] = (),
    dest_dir: Path,
    stem: str,
    max_bytes: int,
) -> Path:
    """Скачивает один файл карусели на диск и возвращает путь."""
    content_type, data = await fetch_url_bytes(url, headers=headers, max_bytes=max_bytes, timeout=60.0)
    ext = _sniff_ext(data, kind)
    if ext is None:
        raise MediaDownloadError(f"неизвестный тип файла ({content_type or 'без Content-Type'})")
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"{stem}.{ext}"
    with contextlib.suppress(OSError):
        path.unlink()
    path.write_bytes(data)
    return path
