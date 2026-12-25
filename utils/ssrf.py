"""Защита от SSRF: только http/https, публичные адреса, проверка редиректов.

Модуль не зависит от aiogram и легко тестируется подменой resolve_host и fetch_hop.
"""

from __future__ import annotations

import asyncio
import contextlib
import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urljoin, urlsplit

ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {None, 80, 443}
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
}
MAX_REDIRECTS = 5
REDIRECT_STATUSES = {301, 302, 303, 307, 308}


class UrlBlocked(Exception):
    """Ссылка не прошла проверку безопасности."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


def _ip_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def validate_url_syntax(url: str) -> str:
    """Проверяет схему, хост и порт. Возвращает нормализованную ссылку."""
    if not isinstance(url, str) or not url.strip() or len(url) > 2048:
        raise UrlBlocked("format")
    raw = url.strip()
    if any(ch in raw for ch in ("\r", "\n", "\t", " ", "\x00")):
        raise UrlBlocked("format")
    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise UrlBlocked("format", str(exc)) from exc
    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UrlBlocked("scheme")
    if parts.username or parts.password:
        raise UrlBlocked("credentials")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UrlBlocked("host")
    if host in BLOCKED_HOSTNAMES or host.endswith(".localhost") or host.endswith(".local"):
        raise UrlBlocked("private")
    try:
        port = parts.port
    except ValueError as exc:
        raise UrlBlocked("format", str(exc)) from exc
    if port not in ALLOWED_PORTS:
        raise UrlBlocked("port")
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        if _ip_blocked(ipaddress.ip_address(host.strip("[]"))):
            raise UrlBlocked("private")
    return raw


async def resolve_host(host: str, port: int) -> list[str]:
    """Все адреса, куда ведёт имя. Подменяется в тестах."""
    loop = asyncio.get_running_loop()
    try:
        infos = await asyncio.wait_for(
            loop.getaddrinfo(host, port, type=socket.SOCK_STREAM), timeout=10
        )
    except (TimeoutError, OSError):
        return []
    addresses: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and sockaddr[0] not in addresses:
            addresses.append(sockaddr[0])
    return addresses


async def ensure_host_public(host: str, port: int) -> None:
    """Имя должно резолвиться только в публичные адреса."""
    addresses = await resolve_host(host, port)
    if not addresses:
        raise UrlBlocked("dns")
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address.split("%")[0])
        except ValueError as exc:
            raise UrlBlocked("private", address) from exc
        if _ip_blocked(ip):
            raise UrlBlocked("private", address)


def fetch_hop(url: str, timeout: float = 10.0) -> tuple[int, str | None]:
    """Один HTTP(S)-запрос без тела: возвращает (код, Location). Подменяется в тестах."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = parts.port
    if parts.scheme == "https":
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            host, port or 443, timeout=timeout, context=ssl.create_default_context()
        )
    else:
        conn = http.client.HTTPConnection(host, port or 80, timeout=timeout)
    try:
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        connection = conn
        connection.request(
            "GET", path, headers={"User-Agent": "Mozilla/5.0 (compatible; VideoDownloaderPro)", "Range": "bytes=0-0"}
        )
        response = connection.getresponse()
        location = response.getheader("Location")
        return response.status, location
    finally:
        with contextlib.suppress(Exception):
            conn.close()


async def check_redirects(url: str, *, max_hops: int = MAX_REDIRECTS) -> None:
    """Идёт по редиректам вручную и проверяет каждый адрес заново.

    Цель — не пропустить переход на внутренний адрес. Если редиректы
    зациклились или их слишком много, проверку просто прекращаем:
    такие ссылки — обычное дело у сокращателей, и дальше их обработает yt-dlp.
    """
    current = validate_url_syntax(url)
    seen: set[str] = set()
    for _ in range(max_hops + 1):
        if current in seen:
            return
        seen.add(current)
        parts = urlsplit(current)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        await ensure_host_public(parts.hostname or "", port)
        try:
            status, location = await asyncio.to_thread(fetch_hop, current)
        except UrlBlocked:
            raise
        except Exception:  # noqa: BLE001 — сеть может не ответить, это не SSRF
            return
        if status in REDIRECT_STATUSES and location:
            current = validate_url_syntax(urljoin(current, location.strip()))
            continue
        return


async def ensure_safe_url(url: str, *, follow_redirects: bool = True) -> str:
    """Полная проверка пользовательской ссылки перед передачей в yt-dlp."""
    checked = validate_url_syntax(url)
    parts = urlsplit(checked)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    await ensure_host_public(parts.hostname or "", port)
    if follow_redirects:
        await check_redirects(checked)
    return checked
