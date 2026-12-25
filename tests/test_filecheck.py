import pytest

from utils.filecheck import UnsafeFile, guess_kind, validate_media_file

MP4_HEAD = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 32
MP3_HEAD = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 32
OGG_HEAD = b"OggS" + b"\x00" * 32


def _write(tmp_path, name, data=MP4_HEAD):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_valid_mp4_passes(tmp_path):
    validate_media_file(_write(tmp_path, "video.mp4"), "video")


def test_valid_mp3_passes(tmp_path):
    validate_media_file(_write(tmp_path, "audio.mp3", MP3_HEAD), "audio")


def test_valid_m4a_passes(tmp_path):
    validate_media_file(_write(tmp_path, "audio.m4a", MP4_HEAD), "audio")


def test_valid_webm_passes(tmp_path):
    validate_media_file(_write(tmp_path, "video.webm", b"\x1a\x45\xdf\xa3" + b"\x00" * 32), "video")


@pytest.mark.parametrize("name", ["virus.exe", "script.sh", "run.bat", "page.html", "code.py", "app.apk", "x.js"])
def test_executable_extensions_rejected(tmp_path, name):
    with pytest.raises(UnsafeFile):
        validate_media_file(_write(tmp_path, name, MP4_HEAD), "video")


def test_unknown_extension_rejected(tmp_path):
    with pytest.raises(UnsafeFile):
        validate_media_file(_write(tmp_path, "file.xyz", MP4_HEAD), "video")


def test_elf_content_with_mp4_extension_rejected(tmp_path):
    with pytest.raises(UnsafeFile):
        validate_media_file(_write(tmp_path, "video.mp4", b"\x7fELF" + b"\x00" * 40), "video")


def test_shell_script_content_rejected(tmp_path):
    with pytest.raises(UnsafeFile):
        validate_media_file(_write(tmp_path, "video.mp4", b"#!/bin/sh\nrm -rf /\n"), "video")


def test_mismatched_content_rejected(tmp_path):
    with pytest.raises(UnsafeFile):
        validate_media_file(_write(tmp_path, "video.mp4", b"\xff\xd8\xff\xe0" + b"\x00" * 40), "video")


def test_kind_mismatch_rejected(tmp_path):
    with pytest.raises(UnsafeFile):
        validate_media_file(_write(tmp_path, "clip.mp4", MP4_HEAD), "audio")


def test_missing_file_rejected(tmp_path):
    with pytest.raises(UnsafeFile):
        validate_media_file(tmp_path / "none.mp4", "video")


def test_guess_kind():
    assert guess_kind_from(b"OggS\x00") == "ogg"
    assert guess_kind_from(b"fLaC\x00") == "flac"
    assert guess_kind_from(b"\xff\xd8\xff\xe0") == "jpeg"
    assert guess_kind_from(b"nonsense") is None


def guess_kind_from(data):
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "f.bin"
        path.write_bytes(data)
        return guess_kind(path)


def test_ogg_audio_passes(tmp_path):
    validate_media_file(_write(tmp_path, "voice.ogg", OGG_HEAD), "audio")
