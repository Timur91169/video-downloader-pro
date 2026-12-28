import sys
from pathlib import Path

import pytest

from services.transcode import TranscodeCancelled, VideoTranscoder


def test_build_args_contains_nostats():
    t = VideoTranscoder()
    t.ffmpeg_path = "/usr/bin/ffmpeg"
    args = t.build_args(
        Path("/tmp/in.mp4"),
        Path("/tmp/out.mp4"),
        scale_filter="scale=2:2",
        video_bitrate=1000,
        audio_bitrate=128000,
    )
    assert "-nostats" in args


async def test_run_drains_large_stderr():
    t = VideoTranscoder()
    args = [sys.executable, "-c", "import sys; [sys.stderr.write('x'*1000) for _ in range(200)]; sys.stderr.flush()"]
    await t._run(args, lambda: False, 10)


async def test_run_cancel():
    t = VideoTranscoder()
    args = [sys.executable, "-c", "import time; time.sleep(10)"]
    with pytest.raises(TranscodeCancelled):
        await t._run(args, lambda: True, 10)


async def test_run_timeout():
    t = VideoTranscoder()
    args = [sys.executable, "-c", "import time; time.sleep(10)"]
    with pytest.raises(TimeoutError):
        await t._run(args, lambda: False, 0.2)
