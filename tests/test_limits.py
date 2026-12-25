from datetime import datetime, timezone

from services.limits import (
    AntiSpam,
    RateLimiter,
    can_download,
    day_bounds_iso,
    effective_max_size_bytes,
    effective_max_size_mb,
    format_local_time,
)


def test_effective_size_never_above_telegram_limit():
    assert effective_max_size_mb(100) == 50
    assert effective_max_size_mb(20) == 20
    assert effective_max_size_mb(0) == 1
    assert effective_max_size_bytes(50) == 50 * 1024 * 1024


def test_can_download():
    assert can_download(4, 5)
    assert not can_download(5, 5)
    assert can_download(100, 5, is_admin=True)
    assert can_download(100, 0)


def test_day_bounds_moscow():
    moment = datetime(2026, 12, 24, 22, 30, tzinfo=timezone.utc)
    start, end = day_bounds_iso(moment, "Europe/Moscow")
    assert start == "2026-12-24T21:00:00+00:00"
    assert end == "2026-12-25T21:00:00+00:00"


def test_format_local_time():
    assert format_local_time("2026-01-01T10:00:00+00:00", "Europe/Moscow") == "01.01 13:00"
    assert format_local_time(None) == ""
    assert format_local_time("bad") == "bad"


def test_antispam():
    spam = AntiSpam(5)
    assert spam.check(1, now=100.0)
    assert not spam.check(1, now=102.0)
    assert spam.check(1, now=106.0)
    assert spam.check(2, now=106.0)
    zero = AntiSpam(0)
    assert zero.check(1, now=1.0) and zero.check(1, now=1.0)


def test_rate_limiter_window():
    limiter = RateLimiter(limit=3, window_seconds=10)
    assert limiter.allow(1, now=0)
    assert limiter.allow(1, now=1)
    assert limiter.allow(1, now=2)
    assert not limiter.allow(1, now=3)
    assert limiter.allow(2, now=3)
    assert limiter.allow(1, now=12)
