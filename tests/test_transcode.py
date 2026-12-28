import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from services.transcode import (
    TranscodeCancelled,
    TranscodeError,
    VideoProbe,
    VideoTranscoder,
)

MB = 1024 * 1024


def make_transcoder():
    return VideoTranscoder()


def test_choose_size_vertical_large():
    probe = VideoProbe(1080, 1920, "h264", "aac", "yuv420p", 10.0, None)
    assert VideoTranscoder().choose_size(probe) == (1080, 1920)


def test_choose_size_vertical_small():
    probe = VideoProbe(360, 640, "h264", "aac", "yuv420p", 10.0, None)
    assert VideoTranscoder().choose_size(probe) == (720, 1280)


def test_choose_size_horizontal():
    probe = VideoProbe(1920, 1080, "h264", "aac", "yuv420p", 10.0, None)
    assert VideoTranscoder().choose_size(probe) is None


def test_build_scale_filter_vertical():
    probe = VideoProbe(360, 640, "h264", "aac", "yuv420p", 10.0, None)
    f = VideoTranscoder().build_scale_filter(probe, (720, 1280))
    assert "pad=720:1280" in f
    assert "format=yuv420p" in f


def test_build_scale_filter_horizontal():
    probe = VideoProbe(1920, 1080, "h264", "aac", "yuv420p", 10.0, None)
    f = VideoTranscoder().build_scale_filter(probe, None)
    assert "format=yuv420p" in f


def test_needs_transcode_ok(monkeypatch):
    t = VideoTranscoder()
    monkeypatch.setattr(
        t, "probe", lambda p: VideoProbe(1080, 1920, "h264", "aac", "yuv420p", 10.0, None)
    )
    p = Path("/tmp/x.mp4")
    p.write_bytes(b"\x00" * 10)
    try:
        assert t.needs_transcode(p, max_bytes=1000) is False
    finally:
        p.unlink(missing_ok=True)


def test_needs_transcode_bad_codec(monkeypatch):
    t = VideoTranscoder()
    monkeypatch.setattr(
        t, "probe", lambda p: VideoProbe(1080, 1920, "vp9", "aac", "yuv420p", 10.0, None)
    )
    p = Path("/tmp/x.mp4")
    p.write_bytes(b"\x00" * 10)
    try:
        assert t.needs_transcode(p, max_bytes=1000) is True
    finally:
        p.unlink(missing_ok=True)


def test_needs_transcode_bad_pixfmt(monkeypatch):
    t = VideoTranscoder()
    monkeypatch.setattr(
        t, "probe", lambda p: VideoProbe(1080, 1920, "h264", "aac", "yuv444p", 10.0, None)
    )
    p = Path("/tmp/x.mp4")
    p.write_bytes(b"\x00" * 10)
    try:
        assert t.needs_transcode(p, max_bytes=1000) is True
    finally:
        p.unlink(missing_ok=True)


def test_needs_transcode_too_large(monkeypatch):
    t = VideoTranscoder()
    monkeypatch.setattr(
        t, "probe", lambda p: VideoProbe(1080, 1920, "h264", "aac", "yuv420p", 10.0, None)
    )
    p = Path("/tmp/x.mp4")
    p.write_bytes(b"\x00" * 100)
    try:
        assert t.needs_transcode(p, max_bytes=10) is True
    finally:
        p.unlink(missing_ok=True)


def test_needs_transcode_vertical_wrong_ratio(monkeypatch):
    t = VideoTranscoder()
    monkeypatch.setattr(
        t, "probe", lambda p: VideoProbe(1080, 1920, "h264", "aac", "yuv420p", 10.0, None)
    )
    # width/height = 1080/1920 = 0.5625 ~ 9/16, ok. Use 1080x1440 ratio 0.75 -> bad
    monkeypatch.setattr(
        t, "probe", lambda p: VideoProbe(1080, 1440, "h264", "aac", "yuv420p", 10.0, None)
    )
    p = Path("/tmp/x.mp4")
    p.write_bytes(b"\x00" * 10)
    try:
        assert t.needs_transcode(p, max_bytes=1000) is True
    finally:
        p.unlink(missing_ok=True)


def test_cancel_raises():
    t = VideoTranscoder()
    # force available
    t.ffmpeg_path = "/bin/true"
    t.ffprobe_path = "/bin/true"

    async def run():
        with pytest.raises(TranscodeCancelled):
            await t.transcode(
                "/tmp/in.mp4",
                "/tmp/out.mp4",
                max_bytes=1000,
                cancel_check=lambda: True,
                timeout=10,
            )

    asyncio.run(run())


def test_timeout_raises():
    t = VideoTranscoder()
    # make available but point to real ffmpeg; timeout 0
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg:
        pytest.skip("ffmpeg not available")
    t.ffmpeg_path = ffmpeg
    t.ffprobe_path = ffprobe

    async def run():
        # create a minimal input file that probe fails on? needs_transcode True due to probe None
        src = Path("/tmp/tt_in.mp4")
        src.write_bytes(b"\x00" * 10)
        dst = Path("/tmp/tt_out.mp4")
        try:
            with pytest.raises((TimeoutError, TranscodeError)):
                await t.transcode(src, dst, max_bytes=1000, cancel_check=lambda: False, timeout=0.001)
        finally:
            src.unlink(missing_ok=True)
            dst.unlink(missing_ok=True)

    asyncio.run(run())


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not available")
def test_real_transcode(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    t = VideoTranscoder(ffmpeg=ffmpeg, ffprobe=ffprobe)
    src = tmp_path / "in.mp4"
    dst = tmp_path / "out.mp4"
    # generate a non-h264 input
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=1:size=320x240:rate=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:duration=1",
            "-c:v",
            "mpeg4",
            "-c:a",
            "mp3",
            "-shortest",
            str(src),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    assert src.is_file()
    result = asyncio.run(t.transcode(src, dst, max_bytes=5 * MB, cancel_check=lambda: False, timeout=120))
    assert result == dst
    assert dst.is_file()
    probe = t.probe(dst)
    assert probe is not None
    assert probe.video_codec == "h264"
    assert probe.audio_codec == "aac"
    assert probe.pix_fmt == "yuv420p"
    assert dst.suffix == ".mp4"
