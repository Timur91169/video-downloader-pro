import asyncio

import pytest
from aiogram.exceptions import TelegramBadRequest

from downloader import Downloader, JobRequest
from downloader.core import Attempt, try_candidates
from services.ytdlp import YtdlpError, build_format, candidate_specs

MB = 1024 * 1024
MP4_HEAD = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 32
MP3_HEAD = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 32


class TelegramTooBigError(TelegramBadRequest):
    def __init__(self):
        Exception.__init__(self, "Bad Request: file is too big")
        self.message = "Bad Request: file is too big"


class FakeYt:
    def __init__(self, sizes=None, estimates=None, *, unsafe=False, hang=False, fail_once=None):
        self.sizes = sizes or {}
        self.estimates = estimates or {}
        self.unsafe = unsafe
        self.hang = hang
        self.fail_once = set(fail_once or [])
        self.downloads = []
        self.estimates_calls = []

    async def estimate(self, url, spec):
        self.estimates_calls.append((spec.kind, spec.quality))
        return self.estimates.get((spec.kind, spec.quality))

    async def download(self, url, spec, dest_dir, progress):
        key = (spec.kind, spec.quality)
        self.downloads.append(key)
        if key in self.fail_once:
            self.fail_once.discard(key)
            raise YtdlpError("download_failed", "temporary network error", retryable=True)
        if self.hang:
            await asyncio.sleep(10)
        if self.unsafe:
            path = dest_dir / "evil.exe"
            path.write_bytes(b"MZ" + b"\x00" * 100)
            return path
        ext = "mp4" if spec.kind == "video" else spec.quality
        path = dest_dir / f"{spec.kind}-{spec.quality}.{ext}"
        head = MP4_HEAD if spec.kind == "video" or spec.quality == "m4a" else MP3_HEAD
        with path.open("wb") as fh:
            fh.write(head)
            fh.truncate(self.sizes.get(key, 1 * MB))
        return path


class FakeRepo:
    def __init__(self):
        self.records = []

    async def add_download(self, **kwargs):
        self.records.append(kwargs)
        return len(self.records)


class FakeMessage:
    def __init__(self):
        self.edits = []
        self.videos = []
        self.audios = []
        self.documents = []
        self.answers = []
        self.photos = []
        self.albums = []
        self.deleted = False

    async def edit_text(self, text, reply_markup=None, **kwargs):
        self.edits.append(text)

    async def answer(self, text, **kwargs):
        self.answers.append(text)

    async def answer_video(self, video, caption=None, supports_streaming=None, **kwargs):
        self.videos.append(caption)

    async def answer_audio(self, audio, caption=None, **kwargs):
        self.audios.append(caption)

    async def answer_document(self, document, caption=None, **kwargs):
        self.documents.append(caption)

    async def answer_photo(self, photo, caption=None, **kwargs):
        self.photos.append(caption)

    async def answer_media_group(self, media):
        self.albums.append([item.caption for item in media])

    async def delete(self):
        self.deleted = True


class TooBigMessage(FakeMessage):
    def __init__(self):
        super().__init__()
        self.raised = False

    async def answer_video(self, video, caption=None, supports_streaming=None, **kwargs):
        if not self.raised:
            self.raised = True
            raise TelegramTooBigError
        await super().answer_video(video, caption)


def make_downloader(tmp_path, fake_yt, *, timeout=60.0):
    repo = FakeRepo()
    dl = Downloader(
        yt=fake_yt,
        repo=repo,
        temp_dir=tmp_path / "dl",
        edit_interval=0.01,
        download_timeout=timeout,
    )
    return dl, repo


def make_request(message, *, quality="720", kind="video", notify=True):
    return JobRequest(
        user_id=1,
        chat_id=1,
        url="https://example.com/v",
        title="Видео",
        kind=kind,
        quality=quality,
        max_file_size=50 * MB,
        progress_message=message,
        lang="ru",
        platform="YouTube",
        notify=notify,
    )


async def test_fallback_720_to_360(tmp_path):
    sizes = {("video", "720"): 80 * MB, ("video", "480"): 60 * MB, ("video", "360"): 30 * MB}
    fake_yt = FakeYt(sizes)
    dl, repo = make_downloader(tmp_path, fake_yt)
    msg = FakeMessage()

    result = await dl.perform(make_request(msg))

    assert result.status == "sent" and result.spec.quality == "360"
    assert fake_yt.downloads == [("video", "720"), ("video", "480"), ("video", "360")]
    assert repo.records[-1]["status"] == "done" and repo.records[-1]["format"] == "mp4"
    assert list((tmp_path / "dl").iterdir()) == []
    assert msg.videos == ["<b>Видео</b>"]


async def test_fallback_to_audio_when_video_too_big(tmp_path):
    sizes = {
        ("video", "1080"): 120 * MB,
        ("video", "720"): 90 * MB,
        ("video", "480"): 70 * MB,
        ("video", "360"): 70 * MB,
        ("audio", "m4a"): 12 * MB,
    }
    fake_yt = FakeYt(sizes)
    dl, repo = make_downloader(tmp_path, fake_yt)
    msg = FakeMessage()

    result = await dl.perform(make_request(msg, quality="1080"))

    assert result.status == "sent"
    assert (result.spec.kind, result.spec.quality) == ("audio", "m4a")
    assert fake_yt.downloads == [
        ("video", "1080"), ("video", "720"), ("video", "480"), ("video", "360"), ("audio", "m4a"),
    ]
    assert msg.audios == ["<b>Видео</b>"]
    assert repo.records[-1]["kind"] == "audio" and repo.records[-1]["format"] == "m4a"


async def test_polite_too_large_when_nothing_fits(tmp_path):
    sizes = {("video", q): 120 * MB for q in ("720", "480", "360")}
    sizes.update({("audio", q): 70 * MB for q in ("m4a", "mp3")})
    fake_yt = FakeYt(sizes)
    dl, repo = make_downloader(tmp_path, fake_yt)
    msg = FakeMessage()

    result = await dl.perform(make_request(msg))

    assert result.status == "too_large"
    assert not msg.videos and not msg.audios and not msg.documents
    assert "слишком большой" in msg.edits[-1] and "50,0 МБ" in msg.edits[-1]
    assert repo.records[-1]["status"] == "too_large"
    assert fake_yt.downloads == [
        ("video", "720"), ("video", "480"), ("video", "360"), ("audio", "m4a"), ("audio", "mp3"),
    ]
    assert list((tmp_path / "dl").iterdir()) == []


async def test_estimate_skips_large_without_download(tmp_path):
    fake_yt = FakeYt(
        sizes={("video", "480"): 60 * MB, ("video", "360"): 20 * MB},
        estimates={("video", "720"): 500 * MB},
    )
    dl, repo = make_downloader(tmp_path, fake_yt)
    msg = FakeMessage()

    result = await dl.perform(make_request(msg))

    assert result.status == "sent"
    assert fake_yt.downloads == [("video", "480"), ("video", "360")]
    assert ("video", "720") in fake_yt.estimates_calls
    assert len(msg.videos) == 1


async def test_telegram_too_big_triggers_fallback(tmp_path):
    sizes = {("video", "720"): 40 * MB, ("video", "480"): 20 * MB}
    fake_yt = FakeYt(sizes)
    dl, repo = make_downloader(tmp_path, fake_yt)
    msg = TooBigMessage()

    result = await dl.perform(make_request(msg))

    assert result.status == "sent"
    assert fake_yt.downloads == [("video", "720"), ("video", "480")]
    assert len(msg.videos) == 1
    assert repo.records[-1]["quality"] == "480"


async def test_unsafe_file_rejected(tmp_path):
    fake_yt = FakeYt(unsafe=True)
    dl, repo = make_downloader(tmp_path, fake_yt)
    msg = FakeMessage()

    result = await dl.perform(make_request(msg, quality="360"))

    assert result.status == "failed" and result.key == "file_unsafe"
    assert msg.videos == []
    assert "проверку безопасности" in msg.edits[-1]
    assert repo.records[-1]["status"] == "failed"
    assert list((tmp_path / "dl").iterdir()) == []


async def test_cancel_removes_temp_files(tmp_path):
    fake_yt = FakeYt(hang=True)
    dl, repo = make_downloader(tmp_path, fake_yt, timeout=60.0)
    msg = FakeMessage()
    task = asyncio.create_task(dl.perform(make_request(msg)))
    await asyncio.sleep(0.1)
    assert dl.cancel_user(1) == 1
    result = await asyncio.wait_for(task, timeout=5)

    assert result.status == "cancelled"
    assert list((tmp_path / "dl").iterdir()) == []
    assert repo.records[-1]["status"] == "cancelled"
    assert "отменена" in msg.edits[-1]


async def test_timeout_returns_friendly_error(tmp_path):
    fake_yt = FakeYt(hang=True)
    dl, repo = make_downloader(tmp_path, fake_yt)
    dl.download_timeout = 0.2
    msg = FakeMessage()

    result = await dl.perform(make_request(msg, quality="360"))

    assert result.status == "failed" and result.key == "timeout"
    assert "времени" in msg.edits[-1]
    assert list((tmp_path / "dl").iterdir()) == []


async def test_retry_on_transient_error(tmp_path):
    fake_yt = FakeYt(fail_once={("video", "360")})
    dl, repo = make_downloader(tmp_path, fake_yt)
    msg = FakeMessage()

    result = await dl.perform(make_request(msg, quality="360"))

    assert result.status == "sent"
    assert fake_yt.downloads == [("video", "360"), ("video", "360")]
    assert len(msg.videos) == 1


async def test_disk_full_is_reported(tmp_path, monkeypatch):
    from downloader import core

    fake_yt = FakeYt()
    dl, repo = make_downloader(tmp_path, fake_yt)
    msg = FakeMessage()
    from types import SimpleNamespace

    monkeypatch.setattr(core.shutil, "disk_usage", lambda path: SimpleNamespace(total=1000, used=500, free=10 * MB))

    result = await dl.perform(make_request(msg, quality="360"))

    assert result.status == "failed" and result.key == "disk_full"
    assert fake_yt.downloads == []
    assert "места" in msg.edits[-1]


async def test_progress_edits_and_single_caption(tmp_path):
    fake_yt = FakeYt(sizes={("video", "360"): 5 * MB})
    dl, repo = make_downloader(tmp_path, fake_yt)
    msg = FakeMessage()

    result = await dl.perform(make_request(msg, quality="360", notify=True))

    assert result.status == "sent"
    assert any("В очереди" in text for text in msg.edits)
    # один текст — в подписи к файлу; второго сообщения и сообщения прогресса нет
    assert msg.videos == ["<b>Видео</b>"]
    assert msg.answers == []
    assert msg.deleted is True
    msg2 = FakeMessage()
    await dl.perform(make_request(msg2, quality="360", notify=False))
    assert msg2.answers == []
    assert msg2.deleted is True


async def test_long_title_caption_stays_within_limit(tmp_path):
    fake_yt = FakeYt(sizes={("video", "360"): 5 * MB})
    dl, repo = make_downloader(tmp_path, fake_yt)
    msg = FakeMessage()
    req = make_request(msg, quality="360")
    req.title = "Очень длинное название " * 100

    result = await dl.perform(req)

    assert result.status == "sent"
    caption = msg.videos[0]
    assert len(caption) <= 1024
    assert caption.startswith("<b>Очень длинное название")
    assert msg.answers == []


async def test_try_candidates_unit():
    plan = {"720": "too_large", "480": "failed", "360": "ok"}
    calls = []

    async def attempt_fn(spec):
        calls.append(spec.quality)
        return Attempt(spec, plan[spec.quality])

    final, attempts = await try_candidates(candidate_specs("video", "720"), attempt_fn)
    assert final is not None and final.status == "failed" and final.spec.quality == "480"
    assert calls == ["720", "480"] and len(attempts) == 2


def test_apply_limits():
    dl = Downloader(yt=FakeYt(), repo=FakeRepo(), temp_dir=Path_temp())
    dl.apply_limits(per_user_limit=5, global_limit=7, download_timeout=120)
    assert dl.per_user_limit == 5 and dl.global_limit == 7 and dl.download_timeout == 120


def Path_temp():
    import tempfile
    from pathlib import Path

    return Path(tempfile.mkdtemp())


@pytest.mark.parametrize("quality", ["best", "1080", "720", "480", "360"])
def test_spec_build(quality):
    assert build_format("video", quality).kind == "video"
