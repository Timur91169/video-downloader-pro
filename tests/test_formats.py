import pytest

from database.repo import UserPrefs
from services.ytdlp import (
    MediaInfo,
    YtdlpError,
    available_qualities,
    build_format,
    candidate_specs,
    estimate_size,
    is_quality_available,
    map_error,
    parse_info,
    resolve_preferences,
    spec_label,
)

MB = 1024 * 1024


def _formats():
    return [
        {"format_id": "18", "height": 360, "vcodec": "avc1", "acodec": "mp4a", "filesize": 10 * MB},
        {"format_id": "137", "height": 1080, "vcodec": "avc1", "acodec": "none", "filesize": 40 * MB},
        {"format_id": "136", "height": 720, "vcodec": "avc1", "acodec": "none", "filesize": 25 * MB},
        {"format_id": "140", "vcodec": "none", "acodec": "mp4a", "ext": "m4a", "filesize": 4 * MB},
    ]


def test_build_video_formats():
    assert "height<=1080" in build_format("video", "1080").selector
    assert build_format("video", "best").selector == "bestvideo+bestaudio/best"
    assert build_format("audio", "mp3").audio_codec == "mp3"
    assert build_format("audio", "m4a").audio_codec == "m4a"


@pytest.mark.parametrize("quality", ["1440", "2160", "4k", "mp3"])
def test_build_format_unknown(quality):
    with pytest.raises(ValueError):
        build_format("video", quality)


def test_available_qualities_only_real():
    # есть 360, 720, 1080 → нет 480
    assert available_qualities(_formats()) == ("best", "1080", "720", "360")


def test_available_qualities_single_height():
    formats = [{"height": 540, "vcodec": "avc1"}]
    assert available_qualities(formats) == ("best",)


def test_available_qualities_no_video():
    assert available_qualities([{"vcodec": "none", "acodec": "mp4a"}]) == ()


def test_size_hints():
    info = parse_info("https://youtube.com/watch?v=1", {"title": "T", "formats": _formats(), "extractor_key": "Youtube"})
    assert info.size_hints["best"] == 44 * MB
    assert info.size_hints["1080"] == 44 * MB
    assert info.size_hints["720"] == 29 * MB
    assert info.size_hints["360"] == 10 * MB
    assert info.size_hints["m4a"] == 4 * MB
    assert info.platform == "YouTube"
    assert info.qualities == ("best", "1080", "720", "360")


def test_parse_info_playlist_truncates():
    entries = [{"webpage_url": f"https://youtu.be/{i}", "title": f"V{i}"} for i in range(15)]
    info = parse_info("https://youtube.com/playlist?list=PL", {"_type": "playlist", "title": "PL", "entries": entries, "playlist_count": 15})
    assert info.is_playlist and len(info.entries) == 10 and info.truncated
    assert info.entries[0].url == "https://youtu.be/0"


def test_parse_info_playlist_flat_ids():
    info = parse_info(
        "https://youtube.com/playlist?list=PL",
        {"_type": "playlist", "entries": [{"id": "abc", "ie_key": "Youtube", "title": "One"}]},
    )
    assert info.entries[0].url == "https://www.youtube.com/watch?v=abc"


def test_candidate_chain_720():
    chain = [(s.kind, s.quality) for s in candidate_specs("video", "720")]
    assert chain == [
        ("video", "720"), ("video", "480"), ("video", "360"),
        ("audio", "m4a"), ("audio", "mp3"),
    ]


def test_candidate_chain_best():
    chain = [(s.kind, s.quality) for s in candidate_specs("video", "best")]
    assert chain == [
        ("video", "best"), ("video", "1080"), ("video", "720"), ("video", "480"), ("video", "360"),
        ("audio", "m4a"), ("audio", "mp3"),
    ]


def test_candidate_chain_audio():
    assert [(s.kind, s.quality) for s in candidate_specs("audio", "mp3")] == [("audio", "mp3"), ("audio", "m4a")]
    assert [(s.kind, s.quality) for s in candidate_specs("audio", "m4a")] == [("audio", "m4a")]


def test_spec_label():
    assert spec_label(build_format("video", "1080")) == "1080p"
    assert spec_label(build_format("video", "best")) == "Лучшее"
    assert spec_label(build_format("audio", "mp3")) == "MP3"


def test_resolve_preferences():
    assert resolve_preferences("video", "auto", UserPrefs(pref_quality="auto")) == ("video", "best")
    assert resolve_preferences("video", "auto", UserPrefs(pref_quality="720")) == ("video", "720")
    assert resolve_preferences("video", "auto", UserPrefs(pref_quality="720", pref_format="mp3")) == ("video", "720")
    assert resolve_preferences("video", "audio", UserPrefs(pref_format="mp3")) == ("audio", "mp3")
    assert resolve_preferences("video", "audio", UserPrefs(pref_format="m4a")) == ("audio", "m4a")
    assert resolve_preferences("audio", "auto", UserPrefs(pref_format="mp3")) == ("audio", "mp3")
    assert resolve_preferences("video", "1080", UserPrefs(pref_quality="720")) == ("video", "1080")


def test_is_quality_available():
    info = MediaInfo(url="u", title="t", duration=1, thumbnail=None, uploader=None, qualities=("best", "720"))
    assert is_quality_available(info, "auto")
    assert is_quality_available(info, "best")
    assert is_quality_available(info, "720")
    assert not is_quality_available(info, "1080")
    assert is_quality_available(info, "mp3")
    assert is_quality_available(info, "audio")


def test_estimate_size():
    assert estimate_size({"filesize": 100}) == 100
    assert estimate_size({"filesize_approx": 50}) == 50
    assert estimate_size({"requested_downloads": [{"filesize": 10}, {"filesize_approx": 20}]}) == 30
    assert estimate_size({}) is None


def test_map_error():
    assert map_error(YtdlpError("private")) == ("private", False)
    assert map_error(Exception("ERROR: Private video"))[0] == "private"
    assert map_error(Exception("Video unavailable"))[0] == "unavailable"
    assert map_error(Exception("Sign in to confirm"))[0] == "login"
    assert map_error(Exception("not available in your country"))[0] == "geo"
    assert map_error(Exception("is live"))[0] == "live"
    assert map_error(Exception("Unsupported URL"))[0] == "unsupported"
    assert map_error(Exception("HTTP Error 503")) == ("download_failed", True)
    assert map_error(Exception("something weird")) == ("download_failed", False)
