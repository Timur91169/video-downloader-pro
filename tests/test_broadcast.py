import asyncio

from aiogram.exceptions import TelegramAPIError

from services.broadcast import BroadcastManager, BroadcastPayload, send_payload


class BlockedError(TelegramAPIError):
    def __init__(self):
        Exception.__init__(self, "Forbidden: bot was blocked by the user")


class FakeBot:
    def __init__(self, blocked=()):
        self.blocked = set(blocked)
        self.messages = []
        self.photos = []

    async def send_message(self, chat_id, text, reply_markup=None, disable_web_page_preview=None):
        if chat_id in self.blocked:
            raise BlockedError
        self.messages.append((chat_id, text, reply_markup))

    async def send_photo(self, chat_id, photo, caption=None, reply_markup=None):
        if chat_id in self.blocked:
            raise BlockedError
        self.photos.append((chat_id, photo, caption, reply_markup))


class FakeRepo:
    def __init__(self):
        self.items = {1: {"id": 1, "status": "draft", "total": 0, "sent": 0, "failed": 0}}
        self.updates = []

    async def update_broadcast(self, bid, **fields):
        self.updates.append(fields)
        self.items[bid].update(fields)


def test_payload_roundtrip_and_button_validation():
    raw = BroadcastPayload(
        type="text",
        text="<b>Привет</b>",
        buttons=[[{"text": "Сайт", "url": "https://example.com"}, {"text": "плохая", "url": "javascript:alert(1)"}]],
    )
    restored = BroadcastPayload.from_json(raw.to_json())
    assert restored.text == "<b>Привет</b>"
    assert restored.buttons == [[{"text": "Сайт", "url": "https://example.com"}]]
    kb = restored.keyboard()
    assert kb is not None and kb.inline_keyboard[0][0].url == "https://example.com"
    assert "кнопок: 1" in restored.summary()


def test_payload_unknown_type_falls_back_to_text():
    payload = BroadcastPayload.from_json('{"type": "evil", "text": "hi"}')
    assert payload.type == "text" and payload.text == "hi"
    assert BroadcastPayload.from_json('{"type":"text","text":"x"}').keyboard() is None


async def test_send_payload_types():
    bot = FakeBot()
    text_payload = BroadcastPayload(type="text", text="hello")
    await send_payload(bot, 1, text_payload)
    assert bot.messages == [(1, "hello", None)]

    photo_payload = BroadcastPayload(type="photo", file_id="FILE", caption="cap")
    await send_payload(bot, 2, photo_payload)
    assert bot.photos == [(2, "FILE", "cap", None)]


async def test_broadcast_manager_counts_blocked_as_failed():
    bot = FakeBot(blocked={2})
    repo = FakeRepo()
    manager = BroadcastManager(bot, repo, delay_seconds=0.0)
    payload = BroadcastPayload(type="text", text="рассылка")
    task = manager.start(1, payload, [1, 2, 3])
    await task

    assert [m[0] for m in bot.messages] == [1, 3]
    item = repo.items[1]
    assert item["status"] == "done"
    assert (item["total"], item["sent"], item["failed"]) == (3, 2, 1)
    assert manager.stats(1) == (3, 2, 1)
    assert not manager.is_running(1)


async def test_broadcast_manager_cancel():
    class SlowBot(FakeBot):
        async def send_message(self, chat_id, text, reply_markup=None, disable_web_page_preview=None):
            await asyncio.sleep(0.01)
            await super().send_message(chat_id, text)

    bot = SlowBot()
    repo = FakeRepo()
    manager = BroadcastManager(bot, repo, delay_seconds=0.01)
    payload = BroadcastPayload(type="text", text="долго")
    task = manager.start(1, payload, list(range(1, 21)))
    await asyncio.sleep(0.03)
    assert manager.cancel(1) is True
    await task
    item = repo.items[1]
    assert item["status"] == "cancelled"
    assert item["sent"] < 20
    assert not manager.cancel(1)


async def test_broadcast_shutdown_cancels_running():
    class VerySlowBot(FakeBot):
        async def send_message(self, chat_id, text, reply_markup=None, disable_web_page_preview=None):
            await asyncio.sleep(5)

    repo = FakeRepo()
    manager = BroadcastManager(VerySlowBot(), repo, delay_seconds=0.0)
    manager.start(1, BroadcastPayload(type="text", text="x"), [1, 2, 3])
    await asyncio.sleep(0.01)
    await asyncio.wait_for(manager.shutdown(), timeout=2)
    assert repo.items[1]["status"] == "cancelled"
