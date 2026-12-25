from utils.links import (
    clean_url,
    detect_platform,
    extract_urls,
    host_of,
    is_playlist_url,
    is_video_with_playlist,
    platform_from_extractor,
    shorten,
)


def test_extract_urls_cleans_punctuation():
    text = "Скачай (https://youtu.be/abc123), и ещё https://tiktok.com/@x/video/1."
    assert extract_urls(text) == ["https://youtu.be/abc123", "https://tiktok.com/@x/video/1"]


def test_extract_urls_without_scheme():
    assert extract_urls("youtu.be/abc123") == ["https://youtu.be/abc123"]
    assert extract_urls("смотри www.tiktok.com/@x/video/1 вот") == ["https://www.tiktok.com/@x/video/1"]
    assert extract_urls("https://vk.com/video-1_2 и vk.com/video-3_4") == [
        "https://vk.com/video-1_2",
        "https://vk.com/video-3_4",
    ]
    assert extract_urls("mail user@site.com/a и file.txt") == []


def test_extract_urls_empty():
    assert extract_urls(None) == []
    assert extract_urls("просто текст") == []


def test_extract_urls_no_duplicates():
    assert extract_urls("https://a.com/1 https://a.com/1") == ["https://a.com/1"]


def test_clean_url_brackets():
    assert clean_url("<https://example.com/a>") == "https://example.com/a"
    assert clean_url('\"https://example.com/a\",') == "https://example.com/a"


def test_detect_platform():
    assert detect_platform("https://www.youtube.com/watch?v=1") == "YouTube"
    assert detect_platform("https://youtu.be/abc") == "YouTube"
    assert detect_platform("https://www.tiktok.com/@u/video/1") == "TikTok"
    assert detect_platform("https://instagram.com/reel/abc") == "Instagram"
    assert detect_platform("https://x.com/user/status/1") == "X (Twitter)"
    assert detect_platform("https://vimeo.com/123") == "Vimeo"
    assert detect_platform("https://facebook.com/watch?v=1") == "Facebook"
    assert detect_platform("https://example.org/video") == "Другая платформа"


def test_platform_from_extractor_fallback():
    assert platform_from_extractor("Vimeo", "https://vimeo.com/1") == "Vimeo"
    assert platform_from_extractor("SomeExtractor", "https://example.org/v") == "SomeExtractor"
    assert platform_from_extractor("unknown_site", "https://example.org/v") == "Unknown Site"
    assert platform_from_extractor(None, "https://example.org/v") == "Другая платформа"


def test_host_of():
    assert host_of("https://www.YouTube.com/watch?v=1") == "youtube.com"
    assert host_of("не ссылка") == ""


def test_video_with_playlist():
    assert is_video_with_playlist("https://youtube.com/watch?v=1&list=PL1")
    assert not is_video_with_playlist("https://youtube.com/watch?v=1")
    assert not is_video_with_playlist("https://youtube.com/playlist?list=PL1")


def test_is_playlist_url():
    assert is_playlist_url("https://youtube.com/playlist?list=PL1")
    assert is_playlist_url("https://soundcloud.com/a/sets/b")
    assert not is_playlist_url("https://youtu.be/abc")


def test_shorten():
    assert shorten("a" * 100, 10).endswith("…")
    assert len(shorten("a" * 100, 10)) == 10
    assert shorten("  много   пробелов  ") == "много пробелов"
