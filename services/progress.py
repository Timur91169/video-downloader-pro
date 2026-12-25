from __future__ import annotations

import threading
from dataclasses import dataclass

from yt_dlp.utils import DownloadCancelled


@dataclass(frozen=True)
class ProgressState:
    status: str = "downloading"  # queued | downloading | processing
    downloaded: int = 0
    total: int | None = None
    percent: float | None = None
    speed: float | None = None


class DownloadProgress:
    """Потокобезопасное хранилище прогресса текущей загрузки."""

    def __init__(self) -> None:
        self._cancel_event = threading.Event()
        self._lock = threading.Lock()
        self._state = ProgressState(status="queued")

    def cancel(self) -> None:
        self._cancel_event.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    @property
    def state(self) -> ProgressState:
        with self._lock:
            return self._state

    def reset(self) -> None:
        with self._lock:
            self._state = ProgressState(status="downloading")

    def hook(self, data: dict) -> None:
        if self.cancelled:
            raise DownloadCancelled("cancelled by user")
        status = data.get("status")
        if status == "downloading":
            downloaded = int(data.get("downloaded_bytes") or 0)
            total = data.get("total_bytes") or data.get("total_bytes_estimate")
            total_int = int(total) if total else None
            percent = min(downloaded / total_int * 100.0, 100.0) if total_int else None
            speed = data.get("speed")
            with self._lock:
                self._state = ProgressState(
                    status="downloading",
                    downloaded=downloaded,
                    total=total_int,
                    percent=percent,
                    speed=float(speed) if speed else None,
                )
        elif status == "finished":
            with self._lock:
                prev = self._state
                self._state = ProgressState(
                    status="processing",
                    downloaded=prev.downloaded or prev.total or 0,
                    total=prev.total,
                    percent=100.0,
                    speed=None,
                )

    def postprocessor_hook(self, data: dict) -> None:
        if self.cancelled:
            raise DownloadCancelled("cancelled by user")
        if data.get("status") == "started":
            with self._lock:
                prev = self._state
                self._state = ProgressState(
                    status="processing",
                    downloaded=prev.downloaded,
                    total=prev.total,
                    percent=100.0,
                    speed=None,
                )
