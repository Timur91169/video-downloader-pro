from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
# Ссылка без схемы: www.youtube.com/watch?v=..., youtu.be/..., vk.com/video...
BARE_URL_RE = re.compile(r"(?<![\w@./-])((?:[a-z0-9-]+\.)+[a-z]{2,24}/[^\s<>\"']*)", re.IGNORECASE)
TRAILING_PUNCTUATION = ".,;:!?)]}\\\"'»"
MAX_URL_LENGTH = 2048

PLATFORMS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("youtube.com", "youtu.be", "music.youtube.com"), "YouTube"),
    (("tiktok.com", "vm.tiktok.com", "vt.tiktok.com"), "TikTok"),
    (("instagram.com", "instagr.am"), "Instagram"),
    (("facebook.com", "fb.watch", "fb.com"), "Facebook"),
    (("twitter.com", "x.com", "t.co"), "X (Twitter)"),
    (("vimeo.com",), "Vimeo"),
    (("vk.com", "vkvideo.ru"), "VK"),
    (("ok.ru",), "OK.ru"),
    (("rutube.ru",), "Rutube"),
    (("soundcloud.com",), "SoundCloud"),
    (("reddit.com", "redd.it"), "Reddit"),
    (("twitch.tv",), "Twitch"),
    (("dailymotion.com", "dai.ly"), "Dailymotion"),
    (("likee.video",), "Likee"),
    (("pinterest.com", "pin.it"), "Pinterest"),
    (("snapchat.com",), "Snapchat"),
    (("tumblr.com",), "Tumblr"),
    (("bandcamp.com",), "Bandcamp"),
    (("bilibili.com", "b23.tv"), "Bilibili"),
    (("odysee.com",), "Odysee"),
    (("streamable.com",), "Streamable"),
    (("vk.com", "vkontakte.ru"), "VK"),
)


def extract_urls(text: str | None) -> list[str]:
    if not text:
        return []
    found: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for match in URL_RE.finditer(text):
        url = clean_url(match.group(0))
        if url:
            found.append((match.start(), url))
            taken.append((match.start(), match.end()))
    for match in BARE_URL_RE.finditer(text):
        if any(start <= match.start() < end for start, end in taken):
            continue
        url = clean_url("https://" + match.group(1))
        if url:
            found.append((match.start(), url))
    result: list[str] = []
    for _, url in sorted(found):
        if url not in result:
            result.append(url)
    return result


def clean_url(url: str) -> str:
    url = url.strip().lstrip("<>\"'([«")
    url = url.rstrip(TRAILING_PUNCTUATION + "<>\"'")
    if len(url) > MAX_URL_LENGTH:
        url = url[:MAX_URL_LENGTH]
    return url


def _query(url: str) -> dict[str, list[str]]:
    try:
        return parse_qs(urlparse(url).query)
    except ValueError:
        return {}


def host_of(url: str) -> str:
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""
    return host.removeprefix("www.").removeprefix("m.").removeprefix("mobile.")


def detect_platform(url: str) -> str:
    """Название платформы по домену. Незнакомые ссылки — «Другая платформа»."""
    host = host_of(url)
    if not host:
        return "Другая платформа"
    for domains, name in PLATFORMS:
        for domain in domains:
            if host == domain or host.endswith("." + domain):
                return name
    return "Другая платформа"


def platform_from_extractor(extractor: str | None, url: str) -> str:
    """Платформа из имени экстрактора yt-dlp, если домен незнаком."""
    known = detect_platform(url)
    if known != "Другая платформа":
        return known
    raw = (extractor or "").replace("_", " ").strip()
    if not raw:
        return known
    words = [w.capitalize() if w.islower() else w for w in raw.split()[:3]]
    return " ".join(words).replace("Youtube", "YouTube").replace("Tiktok", "TikTok")


def is_video_with_playlist(url: str) -> bool:
    """Ссылка на одно видео, в которой заодно торчит параметр list=."""
    query = _query(url)
    return bool(query.get("v")) and bool(query.get("list"))


def is_playlist_url(url: str) -> bool:
    """Быстрая проверка: ссылка явно ведёт на плейлист."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.netloc or "").lower()
    path = (parsed.path or "").lower()
    query = _query(url)
    if query.get("list") and not query.get("v"):
        return True
    if "playlist" in query:
        return True
    if host.endswith("youtube.com") and path.startswith("/playlist"):
        return True
    if "soundcloud.com" in host and "/sets/" in path:
        return True
    return "bandcamp.com" in host and path.startswith("/album")


def shorten(text: str, limit: int = 80) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"
