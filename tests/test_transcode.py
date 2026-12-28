import asyncio
from pathlib import Path

from services.transcode import TranscodeCancelled, TranscodeError
from tests.test_downloader import MB, MP4_HEAD, FakeMessage, FakeYt, make_downloader, make_request

MP4_HEAD_LOCAL = MP4_HEAD


class FakeTranscoder:
    def __init__(self, *, skip=False, fail=False, hang=False, too_big=False, cancelled=False):
        self.calls = []
        self.skip = skip
        self.fail = fail
        self.hang = hang
        self.too_big = too_big
        self.cancelled = cancelled

    async def transcode(self, src, dst, *, max_bytes, cancel_check, timeout):
        self.calls.append((str(src), str(dst), max_bytes))
        if self.hang:
            while not cancel_check():
                await asyncio.sleep(0.05)
            raise TranscodeCancelled()
        if self.cancelled:
            raise TranscodeCancelled()
        if self.fail:
            raise TranscodeError("boom")
        dst = Path(dst)
        size = 2 * MB if self.too_big else 1 * MB
        dst.write_bytes(MP4_HEAD + b"\x00" * (size - len(MP4_HEAD)))
        if self.skip:
            return Path(src)
        return dst


async def test_transcoder_called_for_video(tmp_path):
    fake_yt = FakeYt(sizes={("video", "360"): 5 * MB})
    transcoder = FakeTranscoder()
    dl, repo = make_downloader(tmp_path, fake_yt)
    dl.transcoder = transcoder
    msg = FakeMessage()
    result = await dl.perform(make_request(msg, quality="360"))
    assert result.status == "sent"
    assert len(transcoder.calls) == 1
    assert len(msg.videos) == 1


async def test_transcoder_skipped_for_audio(tmp_path):
    fake_yt = FakeYt(sizes={("audio", "m4a"): 5 * MB})
    transcoder = FakeTranscoder()
    dl, repo = make_downloader(tmp_path, fake_yt)
    dl.transcoder = transcoder
    msg = FakeMessage()
    result = await dl.perform(make_request(msg, quality="m4a", kind="audio"))
    # audio path: candidate_specs includes audio; first video fails? Actually kind audio -> audio spec
    # make_request kind audio sets req.kind audio; candidates audio only
    assert result.status == "sent"
    assert transcoder.calls == []


async def test_transcoder_skip_returns_original(tmp_path):
    fake_yt = FakeYt(sizes={("video", "360"): 5 * MB})
    transcoder = FakeTranscoder(skip=True)
    dl, repo = make_downloader(tmp_path, fake_yt)
    dl.transcoder = transcoder
    msg = FakeMessage()
    result = await dl.perform(make_request(msg, quality="360"))
    assert result.status == "sent"
    assert len(msg.videos) == 1


async def test_transcoder_too_big(tmp_path):
    fake_yt = FakeYt(sizes={("video", "360"): int(0.5 * MB), ("audio", "m4a"): 120 * MB, ("audio", "mp3"): 120 * MB})
    transcoder = FakeTranscoder(too_big=True)
    dl, repo = make_downloader(tmp_path, fake_yt)
    dl.transcoder = transcoder
    msg = FakeMessage()
    req = make_request(msg, quality="360")
    req.max_file_size = 1 * MB  # transcode output 2MB > 1MB
    result = await dl.perform(req)
    assert result.status == "too_large"


async def test_transcoder_fail_fallback(tmp_path):
    fake_yt = FakeYt(sizes={("video", "360"): 5 * MB})
    transcoder = FakeTranscoder(fail=True)
    dl, repo = make_downloader(tmp_path, fake_yt)
    dl.transcoder = transcoder
    msg = FakeMessage()
    result = await dl.perform(make_request(msg, quality="360"))
    assert result.status == "sent"
    assert len(msg.videos) == 1


async def test_transcoder_cancelled(tmp_path):
    fake_yt = FakeYt(sizes={("video", "360"): 5 * MB})
    transcoder = FakeTranscoder(cancelled=True)
    dl, repo = make_downloader(tmp_path, fake_yt)
    dl.transcoder = transcoder
    msg = FakeMessage()
    result = await dl.perform(make_request(msg, quality="360"))
    assert result.status == "cancelled"
