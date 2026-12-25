"""Проверка итоговых файлов: расширение и сигнатура (защита от вредоносных файлов)."""

from __future__ import annotations

from pathlib import Path

VIDEO_EXTENSIONS = {"mp4", "mov", "mkv", "webm", "m4v", "avi", "flv", "3gp"}
AUDIO_EXTENSIONS = {"mp3", "m4a", "ogg", "opus", "flac", "wav", "aac", "wma"}
IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
ALLOWED_EXTENSIONS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS | IMAGE_EXTENSIONS
BLOCKED_EXTENSIONS = {
    "exe", "bat", "cmd", "com", "scr", "pif", "msi", "dll", "sys", "drv",
    "ps1", "psm1", "vbs", "vbe", "js", "jse", "wsf", "wsh", "hta", "lnk",
    "sh", "bash", "zsh", "run", "bin", "elf", "jar", "apk", "ipa", "deb", "rpm",
    "py", "pyc", "pl", "rb", "php", "html", "htm", "svg", "url", "reg",
}

_MP4_BRANDS = {b"ftyp", b"moov", b"mdat", b"wide", b"free", "skip"}


class UnsafeFile(Exception):
    """Файл не прошёл проверку и не должен отправляться пользователю."""


def _head(path: Path, size: int = 16) -> bytes:
    with path.open("rb") as fh:
        return fh.read(size)


def guess_kind(path: Path) -> str | None:
    """Определяет тип содержимого по первым байтам."""
    try:
        head = _head(path, 32)
    except OSError:
        return None
    if len(head) >= 8 and head[4:8] in _MP4_BRANDS:
        return "mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "matroska"
    if head.startswith(b"OggS"):
        return "ogg"
    if head.startswith(b"fLaC"):
        return "flac"
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return "wav"
    if head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return "mp3"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head.startswith(b"RIFF") and head[8:12] == b"AVI ":
        return "avi"
    if head.startswith(b"FLV"):
        return "flv"
    return None


def _kind_compatible(kind: str, magic: str) -> bool:
    if kind == "video":
        return magic in {"mp4", "matroska", "avi", "flv", "ogg"}
    if kind == "audio":
        return magic in {"mp4", "ogg", "flac", "wav", "mp3", "matroska"}
    if kind == "image":
        return magic in {"jpeg", "png", "gif"}
    return False


def validate_media_file(path: Path, kind: str) -> None:
    """Проверяет расширение, сигнатуру файла и что это не исполняемый файл."""
    if not path.is_file():
        raise UnsafeFile("файл не найден")
    ext = path.suffix.lower().lstrip(".")
    if not ext or ext in BLOCKED_EXTENSIONS:
        raise UnsafeFile(f"запрещённое расширение: {ext or 'нет'}")
    if ext not in ALLOWED_EXTENSIONS:
        raise UnsafeFile(f"недопустимое расширение: {ext}")
    if kind == "video" and ext not in VIDEO_EXTENSIONS:
        raise UnsafeFile(f"ожидалось видео, получено .{ext}")
    if kind == "audio" and ext not in AUDIO_EXTENSIONS:
        raise UnsafeFile(f"ожидалось аудио, получено .{ext}")
    head = _head(path, 2)
    if head[:2] == b"MZ" or head[:2] == b"#!" or head[:4] == b"\x7fELF":
        raise UnsafeFile("исполняемый файл")
    magic = guess_kind(path)
    if magic is None or not _kind_compatible(kind, magic):
        raise UnsafeFile("содержимое файла не совпадает с расширением")
