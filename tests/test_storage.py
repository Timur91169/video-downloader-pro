import os
import time

from services.storage import cleanup_over_limit, cleanup_stale, directory_size
from workers.cleanup import cleanup_once


def _age(path, seconds, *, dirs=False):
    moment = time.time() - seconds
    os.utime(path, (moment, moment))


def test_cleanup_stale_removes_only_old_files(tmp_path):
    old_file = tmp_path / "old.mp4"
    old_file.write_bytes(b"x" * 10)
    _age(old_file, 3600)
    fresh_file = tmp_path / "fresh.mp4"
    fresh_file.write_bytes(b"x" * 10)

    removed = cleanup_stale(tmp_path, max_age_seconds=600)

    assert removed == 1 and not old_file.exists() and fresh_file.exists()


def test_cleanup_stale_job_dirs(tmp_path):
    old_dir = tmp_path / "job-old"
    old_dir.mkdir()
    inner = old_dir / "video.mp4"
    inner.write_bytes(b"x" * 10)
    _age(inner, 7200)
    _age(old_dir, 7200)

    fresh_dir = tmp_path / "job-fresh"
    fresh_dir.mkdir()
    fresh_inner = fresh_dir / "video.mp4"
    fresh_inner.write_bytes(b"x" * 10)
    _age(fresh_dir, 7200)  # папка старая, но файл свежий — удалять нельзя

    removed = cleanup_stale(tmp_path, max_age_seconds=600)
    assert removed == 1 and not old_dir.exists() and fresh_inner.exists()


def test_cleanup_all_removes_everything(tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"x")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.mp4").write_bytes(b"x")
    assert cleanup_stale(tmp_path, max_age_seconds=None) == 2
    assert list(tmp_path.iterdir()) == []
    assert cleanup_stale(tmp_path / "missing", max_age_seconds=None) == 0


def test_directory_size(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"x" * 100)
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.bin").write_bytes(b"x" * 50)
    assert directory_size(tmp_path) == 150
    assert directory_size(tmp_path / "missing") == 0


def test_cleanup_over_limit_removes_oldest_and_keeps_fresh(tmp_path):
    old_big = tmp_path / "old-big"
    old_big.mkdir()
    (old_big / "v.mp4").write_bytes(b"x" * 1000)
    _age(old_big / "v.mp4", 3600)
    _age(old_big, 3600)

    old_small = tmp_path / "old-small.mp4"
    old_small.write_bytes(b"x" * 500)
    _age(old_small, 1800)

    fresh = tmp_path / "fresh-dir"
    fresh.mkdir()
    (fresh / "v.mp4").write_bytes(b"x" * 1000)

    removed = cleanup_over_limit(tmp_path, max_bytes=1600)
    assert removed == 1
    assert not old_big.exists()
    assert old_small.exists()
    assert fresh.exists()


def test_cleanup_over_limit_noop_when_under(tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"x" * 10)
    assert cleanup_over_limit(tmp_path, max_bytes=1000) == 0
    assert cleanup_over_limit(tmp_path, max_bytes=0) == 0


def test_cleanup_once_combines_age_and_size(tmp_path):
    old = tmp_path / "old.mp4"
    old.write_bytes(b"x" * 100)
    _age(old, 10000)
    (tmp_path / "new.mp4").write_bytes(b"x" * 100)
    by_age, by_size = cleanup_once(tmp_path, stale_seconds=100, max_bytes=10_000_000)
    assert by_age == 1 and by_size == 0
