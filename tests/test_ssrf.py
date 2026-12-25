import pytest

from utils import ssrf
from utils.ssrf import (
    UrlBlocked,
    check_redirects,
    ensure_host_public,
    ensure_safe_url,
    validate_url_syntax,
)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/file",
        "javascript:alert(1)",
        "gopher://example.com",
        "http://",
        "https://user:pass@example.com/video",
        "https://example.com:8080/video",
        "http://127.0.0.1/admin",
        "http://10.0.0.5/secret",
        "http://192.168.1.1/",
        "http://[::1]/",
        "http://localhost/video",
        "http://foo.localhost/",
        "http://169.254.169.254/latest/meta-data",
        "https://example.com/a b",
        "https://example.com/" + "a" * 3000,
        "",
    ],
)
def test_validate_url_syntax_blocks_bad_urls(url):
    with pytest.raises(UrlBlocked):
        validate_url_syntax(url)


def test_validate_url_syntax_allows_public_urls():
    assert validate_url_syntax("https://www.youtube.com/watch?v=abc") == "https://www.youtube.com/watch?v=abc"
    assert validate_url_syntax("http://example.com/v") == "http://example.com/v"
    assert validate_url_syntax("http://93.184.216.34/v") == "http://93.184.216.34/v"


async def test_ensure_host_public_blocks_private_resolution(monkeypatch):
    async def fake_resolve(host, port):
        return ["10.1.2.3", "93.184.216.34"]

    monkeypatch.setattr(ssrf, "resolve_host", fake_resolve)
    with pytest.raises(UrlBlocked) as info:
        await ensure_host_public("evil.example", 443)
    assert info.value.reason == "private"


async def test_ensure_host_public_blocks_empty_dns(monkeypatch):
    async def fake_resolve(host, port):
        return []

    monkeypatch.setattr(ssrf, "resolve_host", fake_resolve)
    with pytest.raises(UrlBlocked) as info:
        await ensure_host_public("nope.example", 443)
    assert info.value.reason == "dns"


async def test_ensure_host_public_allows_public(monkeypatch):
    async def fake_resolve(host, port):
        return ["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"]

    monkeypatch.setattr(ssrf, "resolve_host", fake_resolve)
    await ensure_host_public("example.com", 443)


async def test_ensure_safe_url_checks_redirects(monkeypatch):
    calls: list[str] = []

    async def fake_resolve(host, port):
        if host == "internal.example":
            return ["192.168.0.10"]
        return ["93.184.216.34"]

    def fake_fetch(url, timeout=10.0):
        calls.append(url)
        if url == "https://public.example/start":
            return 302, "https://internal.example/secret"
        return 200, None

    monkeypatch.setattr(ssrf, "resolve_host", fake_resolve)
    monkeypatch.setattr(ssrf, "fetch_hop", fake_fetch)
    with pytest.raises(UrlBlocked):
        await ensure_safe_url("https://public.example/start")
    assert calls == ["https://public.example/start"]


async def test_redirects_to_public_pass(monkeypatch):
    async def fake_resolve(host, port):
        return ["93.184.216.34"]

    hops = {
        "https://a.example/1": (301, "https://b.example/2"),
        "https://b.example/2": (200, None),
    }
    monkeypatch.setattr(ssrf, "resolve_host", fake_resolve)
    monkeypatch.setattr(ssrf, "fetch_hop", lambda url, timeout=10.0: hops[url])
    await check_redirects("https://a.example/1")


async def test_redirects_loop_is_not_blocked(monkeypatch):
    calls: list[str] = []

    async def fake_resolve(host, port):
        return ["93.184.216.34"]

    def fake_fetch(url, timeout=10.0):
        calls.append(url)
        return 302, "https://a.example/loop"

    monkeypatch.setattr(ssrf, "resolve_host", fake_resolve)
    monkeypatch.setattr(ssrf, "fetch_hop", fake_fetch)
    await check_redirects("https://a.example/loop", max_hops=3)
    assert len(calls) <= 2


async def test_too_many_redirects_is_not_blocked(monkeypatch):
    async def fake_resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(ssrf, "resolve_host", fake_resolve)
    monkeypatch.setattr(
        ssrf, "fetch_hop", lambda url, timeout=10.0: (301, f"https://a.example/{int(url.rsplit('/', 1)[-1]) + 1}")
    )
    await check_redirects("https://a.example/0", max_hops=2)


async def test_network_error_in_redirect_check_is_not_block(monkeypatch):
    async def fake_resolve(host, port):
        return ["93.184.216.34"]

    def boom(url, timeout=10.0):
        raise OSError("network down")

    monkeypatch.setattr(ssrf, "resolve_host", fake_resolve)
    monkeypatch.setattr(ssrf, "fetch_hop", boom)
    await check_redirects("https://a.example/v")
