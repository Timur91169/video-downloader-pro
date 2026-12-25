"""Фото-посты, карусели, альбомы и превью в карточке."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from downloader import Downloader, JobRequest
from services import media as media_service
from services import ytdlp as ytdlp_module
from services.media import MediaDownloadError, MediaTooLarge, download_media_item, fetch_preview
from services.ytdlp import MediaInfo, MediaItem, YtdlpError, YtdlpService

MB = 1024 * 1024
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
MP4_HEAD = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 64


# --- разбор ссылок и данных ---


def test_gallery_info_from_items():
    items = [
        MediaItem("https://cdn.example/a.jpg", "photo"),
        MediaItem("https://cdn.example/b.mp4", "video"),
    ]
    info = ytdlp_module._gallery_info(
        url="https://www.instagram.com/p/abc/",
        platform="Instagram",
        extractor="Instagram",
        title="Пост",
        uploader="author",
        items=items,
    )
    assert info.is_gallery is True
    assert info.thumbnail == "https://cdn.example/a.jpg"
    assert info.has_video is True
    assert [i.kind for i in info.items] == ["photo", "video"]
    assert ytdlp_module._gallery_info(
        url="u", platform="TikTok", extractor="TikTok", title="t", uploader=None, items=[]
    ) is None


def test_best_thumbnail_and_first_url():
    thumbs = [
        {"url": "https://cdn.example/small.jpg", "width": 100, "height": 100},
        {"url": "https://cdn.example/big.jpg", "width": 1080, "height": 1350},
    ]
    assert ytdlp_module._best_thumbnail_url(thumbs) == "https://cdn.example/big.jpg"
    assert ytdlp_module._best_thumbnail_url("https://cdn.example/a.jpg") == "https://cdn.example/a.jpg"
    assert ytdlp_module._best_thumbnail_url([]) is None
    # urlList у TikTok — dict {"0": "..."}
    node = {"imageURL": {"urlList": {"0": "https://cdn.example/t.jpg", "1": "https://cdn.example/t2.jpg"}}}
    assert ytdlp_module._first_url(node) == "https://cdn.example/t.jpg"
    assert ytdlp_module._first_url({"imageURL": {"uri": "x"}}) is None


class FakeIE:
    def __init__(self, raw):
        self.raw = raw

    def _real_initialize(self):
        pass

    def _real_extract(self, url):
        return self.raw


class FakeTTIE:
    def __init__(self, data):
        self.data = data

    def _extract_web_data_and_status(self, url, video_id):
        return self.data, 0


def test_instagram_gallery_extracts_photos_and_videos(monkeypatch):
    raw = {
        "title": "Post by author",
        "channel": "author",
        "_type": "playlist",
        "entries": [
            {
                "id": "one",
                "formats": [],
                "thumbnails": [
                    {"url": "https://cdn.example/p1-small.jpg", "width": 320, "height": 320},
                    {"url": "https://cdn.example/p1-big.jpg", "width": 1080, "height": 1080},
                ],
            },
            {
                "id": "two",
                "formats": [
                    {"url": "https://cdn.example/v-low.mp4", "height": 480, "width": 480},
                    {"url": "https://cdn.example/v-hd.mp4", "height": 1080, "width": 1080},
                ],
                "thumbnails": [{"url": "https://cdn.example/p2.jpg", "width": 720, "height": 720}],
            },
        ],
    }
    import yt_dlp.extractor.instagram as ig_module

    monkeypatch.setattr(ig_module, "InstagramIE", lambda ydl: FakeIE(raw))
    info = ytdlp_module._instagram_gallery("https://www.instagram.com/p/abc/", {"quiet": True})
    assert info is not None and info.is_gallery is True
    assert info.platform == "Instagram"
    assert info.title == "Post by author"
    assert info.thumbnail == "https://cdn.example/p1-big.jpg"
    assert [(i.kind, i.url) for i in info.items] == [
        ("photo", "https://cdn.example/p1-big.jpg"),
        ("video", "https://cdn.example/v-hd.mp4"),
    ]


def test_tiktok_gallery_extracts_images(monkeypatch):
    data = {
        "desc": "Фото-пост",
        "author": {"nickname": "NASA"},
        "imagePost": {
            "images": [
                {"imageURL": {"urlList": {"0": "https://cdn.example/1.jpg"}}},
                {"imageURL": {"urlList": {"0": "https://cdn.example/2.jpg"}}},
            ]
        },
    }
    import yt_dlp.extractor.tiktok as tt_module

    monkeypatch.setattr(tt_module, "TikTokIE", lambda ydl: FakeTTIE(data))
    info = ytdlp_module._tiktok_gallery("https://www.tiktok.com/@nasa/photo/123", {"quiet": True})
    assert info is not None and info.is_gallery is True
    assert info.platform == "TikTok"
    assert info.uploader == "NASA"
    assert [i.url for i in info.items] == ["https://cdn.example/1.jpg", "https://cdn.example/2.jpg"]
    assert info.thumbnail == "https://cdn.example/1.jpg"


def test_tiktok_photo_url_uses_gallery_without_ytdlp(monkeypatch):
    service = YtdlpService(Path("/tmp/ytdlp-test-gallery"))
    called = {"extract": False}
    info = MediaInfo(
        url="u", title="t", duration=None, thumbnail=None, uploader=None,
        platform="TikTok", items=(MediaItem("https://cdn.example/1.jpg", "photo"),), is_gallery=True,
    )

    def fake_extract(self, url, opts, *, download):
        called["extract"] = True
        raise AssertionError("yt-dlp не должен вызываться для /photo/")

    monkeypatch.setattr(YtdlpService, "_extract", fake_extract)
    monkeypatch.setattr(ytdlp_module, "_tiktok_gallery", lambda url, opts: info)
    result = service.fetch_info_sync("https://www.tiktok.com/@nasa/photo/123")
    assert result is info
    assert called["extract"] is False


def test_instagram_no_formats_falls_back_to_gallery(monkeypatch):
    service = YtdlpService(Path("/tmp/ytdlp-test-gallery"))
    info = MediaInfo(
        url="u", title="t", duration=None, thumbnail=None, uploader=None,
        platform="Instagram", items=(MediaItem("https://cdn.example/1.jpg", "photo"),), is_gallery=True,
    )

    def fake_extract(self, url, opts, *, download):
        raise Exception("ERROR: [Instagram] abc: No video formats found!")

    monkeypatch.setattr(YtdlpService, "_extract", fake_extract)
    monkeypatch.setattr(ytdlp_module, "_instagram_gallery", lambda url, opts: info)
    assert service.fetch_info_sync("https://www.instagram.com/p/abc/") is info


def test_instagram_error_without_gallery_stays_error(monkeypatch):
    service = YtdlpService(Path("/tmp/ytdlp-test-gallery"))

    def fake_extract(self, url, opts, *, download):
        raise Exception("ERROR: [Instagram] abc: No video formats found!")

    monkeypatch.setattr(YtdlpService, "_extract", fake_extract)
    monkeypatch.setattr(ytdlp_module, "_instagram_gallery", lambda url, opts: None)
    with pytest.raises(YtdlpError) as excinfo:
        service.fetch_info_sync("https://www.instagram.com/p/abc/")
    assert excinfo.value.key == "download_failed"


# --- скачивание файлов по ссылке ---


async def test_fetch_preview_returns_jpeg(monkeypatch):
    async def fake_fetch(url, **kwargs):
        return "image/jpeg", JPEG

    monkeypatch.setattr(media_service, "fetch_url_bytes", fake_fetch)
    assert await fetch_preview("https://cdn.example/p.jpg") == JPEG


@pytest.mark.parametrize(
    "data",
    [b"GIF89a" + b"\x00" * 20, b"\x00\x00\x00\x18ftypisom" + b"\x00" * 20, b"", b"RIFF\x00\x00\x00\x00WEBP123"],
)
async def test_fetch_preview_rejects_not_photo(monkeypatch, data):
    async def fake_fetch(url, **kwargs):
        return "application/octet-stream", data

    monkeypatch.setattr(media_service, "fetch_url_bytes", fake_fetch)
    assert await fetch_preview("https://cdn.example/p") is None


async def test_fetch_preview_swallows_errors(monkeypatch):
    async def fake_fetch(url, **kwargs):
        raise MediaDownloadError("network")

    monkeypatch.setattr(media_service, "fetch_url_bytes", fake_fetch)
    assert await fetch_preview("https://cdn.example/p.jpg") is None
    assert await fetch_preview("") is None


async def test_download_media_item_saves_photo_and_video(tmp_path, monkeypatch):
    async def fake_fetch(url, **kwargs):
        if url.endswith(".jpg"):
            return "image/jpeg", JPEG
        return "video/mp4", MP4_HEAD

    monkeypatch.setattr(media_service, "fetch_url_bytes", fake_fetch)
    photo = await download_media_item(
        "https://cdn.example/a.jpg", kind="photo", dest_dir=tmp_path, stem="photo_01", max_bytes=MB
    )
    video = await download_media_item(
        "https://cdn.example/b.mp4", kind="video", dest_dir=tmp_path, stem="video_02", max_bytes=MB
    )
    assert photo.suffix == ".jpg" and photo.read_bytes() == JPEG
    assert video.suffix == ".mp4" and video.read_bytes() == MP4_HEAD


async def test_download_media_item_too_large_and_unknown(tmp_path, monkeypatch):
    async def too_large(url, **kwargs):
        raise MediaTooLarge("big")

    monkeypatch.setattr(media_service, "fetch_url_bytes", too_large)
    with pytest.raises(MediaTooLarge):
        await download_media_item(
            "https://cdn.example/a.jpg", kind="photo", dest_dir=tmp_path, stem="x", max_bytes=MB
        )

    async def garbage(url, **kwargs):
        return "text/html", b"<html>nope</html>"

    monkeypatch.setattr(media_service, "fetch_url_bytes", garbage)
    with pytest.raises(MediaDownloadError):
        await download_media_item(
            "https://cdn.example/a", kind="photo", dest_dir=tmp_path, stem="y", max_bytes=MB
        )


# --- отправка галереи ---


class FakeRepo:
    def __init__(self):
        self.records = []

    async def add_download(self, **kwargs):
        self.records.append(kwargs)
        return len(self.records)


class FakeMessage:
    def __init__(self):
        self.edits = []
        self.photos = []
        self.albums = []
        self.videos = []
        self.documents = []
        self.answers = []
        self.deleted = False

    async def edit_text(self, text, reply_markup=None, **kwargs):
        self.edits.append(text)

    async def answer(self, text, **kwargs):
        self.answers.append(text)

    async def answer_photo(self, photo, caption=None, **kwargs):
        self.photos.append(caption)

    async def answer_media_group(self, media):
        self.albums.append([item.caption for item in media])

    async def answer_video(self, video, caption=None, supports_streaming=None, **kwargs):
        self.videos.append(caption)

    async def answer_audio(self, audio, caption=None, **kwargs):
        pass

    async def answer_document(self, document, caption=None, **kwargs):
        self.documents.append(caption)

    async def delete(self):
        self.deleted = True


def make_downloader(tmp_path):
    repo = FakeRepo()
    dl = Downloader(
        yt=SimpleNamespace(),
        repo=repo,
        temp_dir=tmp_path / "dl",
        edit_interval=0.01,
        download_timeout=30.0,
    )
    return dl, repo


def gallery_request(message, items, *, title="Фото-пост"):
    return JobRequest(
        user_id=1,
        chat_id=1,
        url="https://www.instagram.com/p/abc/",
        title=title,
        kind="gallery",
        quality="best",
        max_file_size=50 * MB,
        progress_message=message,
        lang="ru",
        platform="Instagram",
        items=tuple(items),
    )


async def fake_media(url, *, kind, headers, dest_dir, stem, max_bytes):
    dest_dir.mkdir(parents=True, exist_ok=True)
    ext = "jpg" if kind == "photo" else "mp4"
    path = dest_dir / f"{stem}.{ext}"
    path.write_bytes(JPEG if kind == "photo" else MP4_HEAD)
    return path


async def test_gallery_photos_sent_as_one_album_with_single_caption(tmp_path, monkeypatch):
    import downloader.core as core

    monkeypatch.setattr(core, "download_media_item", fake_media)
    dl, repo = make_downloader(tmp_path)
    msg = FakeMessage()
    items = [MediaItem(f"https://cdn.example/{i}.jpg", "photo") for i in range(3)]

    result = await dl.perform(gallery_request(msg, items))

    assert result.status == "sent"
    assert msg.albums == [["<b>Фото-пост</b>", None, None]]
    assert msg.photos == []
    assert msg.videos == []
    assert msg.answers == []
    assert msg.deleted is True
    assert repo.records[-1]["status"] == "done"
    assert repo.records[-1]["kind"] == "photo"
    assert list((tmp_path / "dl").iterdir()) == []


async def test_gallery_mixed_photos_album_and_separate_videos(tmp_path, monkeypatch):
    import downloader.core as core

    monkeypatch.setattr(core, "download_media_item", fake_media)
    dl, repo = make_downloader(tmp_path)
    msg = FakeMessage()
    items = [
        MediaItem("https://cdn.example/1.jpg", "photo"),
        MediaItem("https://cdn.example/2.mp4", "video"),
        MediaItem("https://cdn.example/3.jpg", "photo"),
        MediaItem("https://cdn.example/4.mp4", "video"),
    ]

    result = await dl.perform(gallery_request(msg, items))

    assert result.status == "sent"
    # фото — одним альбомом, подпись только у первого
    assert msg.albums == [["<b>Фото-пост</b>", None]]
    # видео — отдельными сообщениями, без повтора подписи
    assert msg.videos == [None, None]


async def test_gallery_only_videos_caption_on_first_video(tmp_path, monkeypatch):
    import downloader.core as core

    monkeypatch.setattr(core, "download_media_item", fake_media)
    dl, repo = make_downloader(tmp_path)
    msg = FakeMessage()
    items = [
        MediaItem("https://cdn.example/2.mp4", "video"),
        MediaItem("https://cdn.example/4.mp4", "video"),
    ]

    result = await dl.perform(gallery_request(msg, items))

    assert result.status == "sent"
    assert msg.albums == []
    assert msg.videos == ["<b>Фото-пост</b>", None]


async def test_gallery_single_photo_sent_as_photo(tmp_path, monkeypatch):
    import downloader.core as core

    monkeypatch.setattr(core, "download_media_item", fake_media)
    dl, repo = make_downloader(tmp_path)
    msg = FakeMessage()

    result = await dl.perform(gallery_request(msg, [MediaItem("https://cdn.example/1.jpg", "photo")]))

    assert result.status == "sent"
    assert msg.photos == ["<b>Фото-пост</b>"]
    assert msg.albums == []


async def test_gallery_more_than_ten_photos_splits_albums(tmp_path, monkeypatch):
    import downloader.core as core

    monkeypatch.setattr(core, "download_media_item", fake_media)
    dl, repo = make_downloader(tmp_path)
    msg = FakeMessage()
    items = [MediaItem(f"https://cdn.example/{i}.jpg", "photo") for i in range(12)]

    result = await dl.perform(gallery_request(msg, items))

    assert result.status == "sent"
    assert len(msg.albums) == 2
    assert len(msg.albums[0]) == 10 and len(msg.albums[1]) == 2
    assert msg.albums[0][0] == "<b>Фото-пост</b>"
    assert all(caption is None for caption in msg.albums[0][1:])
    assert all(caption is None for caption in msg.albums[1])


async def test_gallery_skips_too_large_photo_and_reports_too_large(tmp_path, monkeypatch):
    import downloader.core as core

    async def too_large(url, **kwargs):
        raise MediaTooLarge("big")

    monkeypatch.setattr(core, "download_media_item", too_large)
    dl, repo = make_downloader(tmp_path)
    msg = FakeMessage()

    result = await dl.perform(gallery_request(msg, [MediaItem("https://cdn.example/1.jpg", "photo")]))

    assert result.status == "too_large"
    assert repo.records[-1]["status"] == "too_large"
    assert "слишком большой" in msg.edits[-1]
    assert msg.photos == [] and msg.albums == []


async def test_gallery_download_failure_reported(tmp_path, monkeypatch):
    import downloader.core as core

    async def broken(url, **kwargs):
        raise MediaDownloadError("network")

    monkeypatch.setattr(core, "download_media_item", broken)
    dl, repo = make_downloader(tmp_path)
    msg = FakeMessage()

    result = await dl.perform(gallery_request(msg, [MediaItem("https://cdn.example/1.jpg", "photo")]))

    assert result.status == "failed" and result.key == "download_failed"
    assert repo.records[-1]["status"] == "failed"


async def test_gallery_cancel_between_items(tmp_path, monkeypatch):
    import downloader.core as core

    started = asyncio.Event()

    async def hanging(url, **kwargs):
        started.set()
        await asyncio.sleep(10)

    monkeypatch.setattr(core, "download_media_item", hanging)
    dl, repo = make_downloader(tmp_path)
    msg = FakeMessage()
    items = [MediaItem("https://cdn.example/1.jpg", "photo"), MediaItem("https://cdn.example/2.jpg", "photo")]
    req = gallery_request(msg, items)
    task = asyncio.create_task(dl.perform(req))
    await asyncio.wait_for(started.wait(), timeout=2)
    dl.cancel_user(1)
    result = await asyncio.wait_for(task, timeout=5)
    assert result.status == "cancelled"
