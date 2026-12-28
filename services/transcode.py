"""Перекодирование видео через ffmpeg: H.264 + AAC, mp4, faststart, yuv420p.

Используется после скачивания, чтобы файл корректно игрался во встроенном
плеере Telegram и принимался загрузчиком Reels Instagram.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_MAX_BYTES = 50 * 1024 * 1024


class TranscodeCancelled(Exception):
    """Перекодирование прервано пользователем."""


class TranscodeError(Exception):
    """ffmpeg не смог перекодировать файл."""


@dataclass(frozen=True)
class VideoProbe:
    width: int
    height: int
    video_codec: str | None
    audio_codec: str | None
    pix_fmt: str | None
    duration: float | None
    bit_rate: int | None


class VideoTranscoder:
    """Обёртка над ffmpeg/ffprobe."""

    def __init__(
        self,
        ffmpeg: str | None = None,
        ffprobe: str | None = None,
        timeout: float = 300.0,
    ) -> None:
        self.ffmpeg_path = ffmpeg or shutil.which("ffmpeg")
        self.ffprobe_path = ffprobe or shutil.which("ffprobe")
        self.timeout = max(10.0, float(timeout))

    @property
    def available(self) -> bool:
        return bool(self.ffmpeg_path and self.ffprobe_path)

    def probe(self, path: Path | str) -> VideoProbe | None:
        path = Path(path)
        if not self.ffprobe_path or not path.is_file():
            return None
        try:
            proc = subprocess.run(
                [
                    self.ffprobe_path,
                    "-v",
                    "error",
                    "-show_streams",
                    "-show_format",
                    "-of",
                    "json",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0 or not proc.stdout:
            return None
        try:
            data = json.loads(proc.stdout)
        except (ValueError, TypeError):
            return None
        streams = data.get("streams") or []
        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if not video_stream:
            return None
        fmt = data.get("format") or {}
        try:
            width = int(video_stream.get("width") or 0)
        except (TypeError, ValueError):
            width = 0
        try:
            height = int(video_stream.get("height") or 0)
        except (TypeError, ValueError):
            height = 0
        duration_raw = fmt.get("duration")
        try:
            duration = float(duration_raw) if duration_raw is not None else None
        except (TypeError, ValueError):
            duration = None
        bit_rate_raw = fmt.get("bit_rate")
        try:
            bit_rate = int(bit_rate_raw) if bit_rate_raw is not None else None
        except (TypeError, ValueError):
            bit_rate = None
        return VideoProbe(
            width=width,
            height=height,
            video_codec=(video_stream.get("codec_name") or "").lower() or None,
            audio_codec=(audio_stream.get("codec_name") or "").lower() if audio_stream else None,
            pix_fmt=(video_stream.get("pix_fmt") or "").lower() or None,
            duration=duration,
            bit_rate=bit_rate,
        )

    def needs_transcode(self, path: Path | str, max_bytes: int | None = None) -> bool:
        path = Path(path)
        if not path.is_file():
            return True
        probe = self.probe(path)
        if probe is None:
            return True
        vc = probe.video_codec or ""
        if vc not in {"h264", "avc1", "avc"}:
            return True
        ac = probe.audio_codec
        if ac is not None and ac not in {"aac"}:
            return True
        if probe.pix_fmt not in {"yuv420p"}:
            return True
        if path.suffix.lower() != ".mp4":
            return True
        if max_bytes is not None:
            try:
                if path.stat().st_size > max_bytes:
                    return True
            except OSError:
                return True
        # Вертикальный исходник: желательно привести к 9:16.
        if probe.height > probe.width and probe.height > 0:
            ratio = probe.width / probe.height
            if abs(ratio - (9 / 16)) > 0.05:
                return True
        return False

    def choose_size(self, probe: VideoProbe | None) -> tuple[int, int] | None:
        if probe is None:
            return None
        if probe.height > probe.width and probe.height > 0:
            if max(probe.width, probe.height) >= 1080:
                return (1080, 1920)
            return (720, 1280)
        return None

    def build_scale_filter(self, probe: VideoProbe | None, size: tuple[int, int] | None) -> str:
        if size is not None:
            w, h = size
            return (
                f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p"
            )
        return "scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,format=yuv420p"

    def build_args(
        self,
        src: Path,
        dst: Path,
        *,
        scale_filter: str,
        video_bitrate: int,
        audio_bitrate: int,
    ) -> list[str]:
        return [
            str(self.ffmpeg_path),
            "-y",
            "-nostats",
            "-i",
            str(src),
            "-vf",
            scale_filter,
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-b:v",
            str(video_bitrate),
            "-maxrate",
            str(int(video_bitrate * 1.2)),
            "-bufsize",
            str(int(video_bitrate * 2)),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-c:a",
            "aac",
            "-b:a",
            str(audio_bitrate),
            str(dst),
        ]

    async def transcode(
        self,
        src: Path | str,
        dst: Path | str,
        *,
        max_bytes: int | None = None,
        cancel_check: Callable[[], bool] | None = None,
        timeout: float | None = None,
    ) -> Path:
        src = Path(src)
        dst = Path(dst)
        cancel_check = cancel_check or (lambda: False)
        if timeout is None:
            timeout = self.timeout
        if max_bytes is None:
            max_bytes = DEFAULT_MAX_BYTES

        if not self.available:
            log.warning("ffmpeg/ffprobe не найдены, перекодирование пропущено")
            return src
        if not self.needs_transcode(src, max_bytes):
            return src

        probe = self.probe(src)
        size = self.choose_size(probe)
        scale_filter = self.build_scale_filter(probe, size)

        duration = probe.duration if probe else None
        audio_bitrate = 128000
        if duration and duration > 0:
            total_bitrate = int(max_bytes * 8 * 0.95 / duration)
            video_bitrate = total_bitrate - audio_bitrate
        else:
            video_bitrate = 4_000_000
        video_bitrate = max(200_000, video_bitrate)

        with suppress(OSError):
            if dst.exists():
                dst.unlink()

        for _ in range(6):
            if cancel_check():
                raise TranscodeCancelled()
            args = self.build_args(
                src,
                dst,
                scale_filter=scale_filter,
                video_bitrate=video_bitrate,
                audio_bitrate=audio_bitrate,
            )
            try:
                await self._run(args, cancel_check, timeout)
            except TranscodeCancelled:
                with suppress(OSError):
                    dst.unlink()
                raise
            except TimeoutError:
                with suppress(OSError):
                    dst.unlink()
                raise
            except Exception as exc:  # noqa: BLE001
                with suppress(OSError):
                    dst.unlink()
                raise TranscodeError(str(exc)) from exc

            if dst.is_file():
                if dst.stat().st_size <= max_bytes:
                    return dst
                # снижаем битрейт и пробуем снова
                video_bitrate = max(200_000, int(video_bitrate * 0.75))
                audio_bitrate = min(audio_bitrate, 96000)
                with suppress(OSError):
                    dst.unlink()
                continue
            raise TranscodeError("ffmpeg не создал выходной файл")

        if dst.is_file():
            return dst
        raise TranscodeError("не удалось вписать файл в лимит")

    async def _run(
        self,
        args: list[str],
        cancel_check: Callable[[], bool],
        timeout: float,
    ) -> None:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        # Читаем stderr параллельно, чтобы буфер трубы не переполнялся
        # при длинных видео (ffmpeg пишет статистику в stderr).
        stderr_task = asyncio.create_task(proc.stderr.read())
        start = asyncio.get_event_loop().time()
        try:
            while True:
                if cancel_check():
                    proc.kill()
                    await proc.wait()
                    stderr_task.cancel()
                    with suppress(BaseException):
                        await stderr_task
                    raise TranscodeCancelled()
                elapsed = asyncio.get_event_loop().time() - start
                remaining = timeout - elapsed
                if remaining <= 0:
                    proc.kill()
                    await proc.wait()
                    stderr_task.cancel()
                    with suppress(BaseException):
                        await stderr_task
                    raise TimeoutError()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=min(0.5, remaining))
                    break
                except TimeoutError:
                    continue
        except asyncio.CancelledError:
            proc.kill()
            with suppress(BaseException):
                await proc.wait()
            stderr_task.cancel()
            with suppress(BaseException):
                await stderr_task
            raise
        stderr_data = b""
        with suppress(TimeoutError, Exception):  # noqa: BLE001
            stderr_data = await asyncio.wait_for(stderr_task, timeout=5)
        if proc.returncode != 0:
            detail = stderr_data.decode("utf-8", errors="replace").strip()
            raise TranscodeError(detail[-500:] if detail else f"ffmpeg exit {proc.returncode}")
