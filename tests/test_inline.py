"""Inline lifecycle tests with a fake Telegram transport."""

import asyncio
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import hikka


class CurlFailed(Exception):
    pass


class Forbidden(Exception):
    pass


class BadRequest(Exception):
    pass


class RetryAfter(Exception):
    pass


class Message:
    pass


class Model:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


stubs = {
    name: MagicMock()
    for name in (
        "grapheme", "aiogram", "aiogram.enums", "aiogram.client.default",
        "aiogram.exceptions", "aiogram.types", "lidfaxtl.errors.rpcerrorlist",
        "lidfaxtl.tl.functions.contacts", "lidfaxtl.tl.types", "lidfaxtl.utils",
        "lidfaxtl.extensions.html", "hikka.database", "hikka.main", "hikka.types",
        "hikka.translations", "hikka.tl_cache", "hikka.utils", "hikka.inline.token_obtainment",
    )
}
stubs["hikka.inline.token_obtainment"].TokenObtainment = type("TokenObtainment", (), {})
stubs["lidfaxtl.errors.rpcerrorlist"].ChatSendInlineForbiddenError = Forbidden
stubs["lidfaxtl.errors.rpcerrorlist"].WebpageCurlFailedError = CurlFailed
stubs["lidfaxtl.tl.types"].Message = Message
stubs["aiogram.exceptions"].TelegramBadRequest = BadRequest
stubs["aiogram.exceptions"].TelegramRetryAfter = RetryAfter
for name in ("Message", "CallbackQuery", "InlineQuery", "InlineKeyboardMarkup", "InlineKeyboardButton"):
    setattr(stubs["aiogram.types"], name, Model)
stubs["hikka.main"].__name__ = "hikka.main"
utils = stubs["hikka.utils"]
utils.rand.side_effect = lambda size: "x" * size
utils.get_chat_id.return_value = 123
utils.apply_exteragram_emojis.side_effect = lambda text: text
utils.array_sum.side_effect = lambda rows: sum(rows, [])
with patch.dict(sys.modules, stubs), patch.dict(vars(hikka)):
    from hikka.inline.core import InlineManager
    from hikka.inline.types import InlineMessage


class InlineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = AsyncMock()
        self.manager = InlineManager(self.client, MagicMock(), MagicMock())
        self.manager.bot = AsyncMock()
        self.manager.translator.getkey.side_effect = lambda key: key
        self.manager._find_caller_sec_map = lambda: None

    def test_media_results_pass_aiogram3_thumbnail_fields(self):
        for kind in ("Photo", "Gif", "Video", "Article", "Document"):
            key = {"Article": "message", "Document": "file"}.get(kind, kind.lower())
            item = {key: "content", "thumb": "preview", "mime_type": "application/zip"}
            self.manager._build_inline_result(item, "info")
            model = getattr(stubs["aiogram.types"], "InlineQueryResult" + kind)
            fields = model.call_args.kwargs
            self.assertEqual(fields["thumbnail_url"], "preview")
            self.assertEqual(fields["title"], "info")
            self.assertNotIn("thumb_url", fields)

    def test_switch_and_web_app_buttons_survive_validation(self):
        rows = [[{"text": "Search", "switch_inline_query_current_chat": ""}],
                [{"text": "Open", "web_app": "https://example.org"}]]
        self.assertEqual(self.manager._validate_markup(rows), rows)
        markup = self.manager.generate_markup(rows)
        self.assertEqual(markup.inline_keyboard[0][0].switch_inline_query_current_chat, "")
        stubs["aiogram.types"].WebAppInfo.assert_called_with(url="https://example.org")
        self.assertEqual(len(markup.inline_keyboard), 2)

    async def test_forbidden_send_does_not_wait_for_feedback(self):
        result = SimpleNamespace(click=AsyncMock(side_effect=Forbidden()))
        self.client.inline_query.return_value = [result]
        for send, args in (
            (self.manager.list, (123, ["text"])),
            (self.manager.gallery, (123, ["photo"])),
            (self.manager.form, ("text", 123)),
        ):
            self.assertFalse(await asyncio.wait_for(send(*args), timeout=0.5))
            self.assertFalse(self.manager._units)
            self.assertFalse(self.manager._error_events)
            self.assertFalse(self.manager._custom_map)

    async def test_only_delete_outgoing_commands_after_success(self):
        message = Message()
        message.reply_to_msg_id = 42
        message.delete = AsyncMock()
        sent = SimpleNamespace(id=7, inline_message_id="sent")
        click = AsyncMock(return_value=sent)
        self.client.inline_query.return_value = [SimpleNamespace(click=click)]
        for send, args in (
            (self.manager.form, ("text", message)),
            (self.manager.list, (message, ["text"])),
            (self.manager.gallery, (message, ["photo"])),
        ):
            for outgoing in (False, True):
                with self.subTest(send=send.__name__, outgoing=outgoing):
                    message.out = outgoing
                    message.delete.reset_mock()
                    self.assertTrue(await send(*args, silent=True))
                    click.assert_awaited_with(123, reply_to=42)
                    self.assertEqual(message.delete.await_count, int(outgoing))

        message.delete.reset_mock()
        click.side_effect = Forbidden()
        self.assertFalse(await self.manager.form("text", message))
        message.delete.assert_not_awaited()

    async def test_deletion_error_preserves_sent_menu(self):
        message = Message()
        message.out = True
        message.reply_to_msg_id = None
        message.delete = AsyncMock(side_effect=Forbidden())
        sent = SimpleNamespace(id=7, inline_message_id="sent")
        click = AsyncMock(return_value=sent)
        self.client.inline_query.return_value = [SimpleNamespace(click=click)]
        with self.assertLogs("hikka.inline.core", level="WARNING"):
            menu = await self.manager.form("text", message)
        self.assertIn(menu.unit_id, self.manager._units)
        click.assert_awaited_once()

    async def test_feedback_id_survives_click(self):
        async def query(bot, uid):
            await self.manager._chosen_inline_handler(
                SimpleNamespace(query=uid, inline_message_id="chosen")
            )
            return [SimpleNamespace(click=AsyncMock(return_value=SimpleNamespace(id=7)))]

        self.client.inline_query.side_effect = query
        result = await self.manager.form("text", 123)
        self.assertIsInstance(result, InlineMessage)
        self.assertEqual(result.inline_message_id, "chosen")
        self.assertFalse(self.manager._error_events)

    async def test_cancelled_query_is_cleaned_up(self):
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def query(*args):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        self.client.inline_query.side_effect = query
        send = asyncio.create_task(self.manager.form("test", 123))
        await asyncio.wait_for(started.wait(), 0.5)
        send.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await send
        self.assertTrue(stopped.is_set())
        self.assertFalse(self.manager._error_events)
        self.assertFalse(self.manager._units)

    async def test_page_errors_do_not_advance_or_destroy_content(self):
        unit = {"strings": ["a", "b"], "current_index": 0, "photos": ["a", "b"],
                "next_handler": lambda: "c"}
        self.manager._units["id"] = unit
        call = AsyncMock()
        await self.manager._list_page(call, -1, "id")
        self.manager.bot.edit_message_text.assert_not_awaited()
        self.manager.bot.edit_message_text.side_effect = RetryAfter()
        await self.manager._list_page(call, 1, "id")
        self.assertEqual(unit["current_index"], 0)
        self.manager.bot.edit_message_media.side_effect = BadRequest()
        with self.assertLogs("hikka.inline.gallery", level="WARNING"):
            await self.manager._gallery_page(call, 1, "id")
        self.assertEqual(unit["photos"], ["a", "b"])
        self.assertEqual(unit["current_index"], 0)
        self.manager.bot.edit_message_media.assert_awaited_once()

    async def test_gallery_replaces_first_photo_after_curl_error(self):
        sent = SimpleNamespace(id=1, inline_message_id="sent")
        click = AsyncMock(side_effect=[CurlFailed(), sent])
        self.client.inline_query.return_value = [SimpleNamespace(click=click)]
        source = AsyncMock(side_effect=["bad", "good", []])
        with patch.object(utils, "rand", side_effect=["first", "second"]):
            self.assertTrue(await self.manager.gallery(123, source))
            await asyncio.sleep(0)
        self.assertEqual(click.await_count, 2)
        self.assertEqual(list(self.manager._units), ["second"])
        unit = self.manager._units["second"]
        self.assertEqual(unit["photo_url"], "good")
        self.assertEqual(unit["photos"], ["good"])
        self.assertFalse(self.manager._error_events)

    async def test_gallery_start_stops_after_three_rejected_urls(self):
        click = AsyncMock(side_effect=CurlFailed())
        self.client.inline_query.return_value = [SimpleNamespace(click=click)]
        self.assertFalse(await self.manager.gallery(123, lambda: "bad"))
        self.assertEqual(click.await_count, 3)
        self.assertFalse(self.manager._units)
        self.assertFalse(self.manager._error_events)
        self.client.send_message.assert_awaited_once_with(123, "inline.invoke_failed")

    async def test_gallery_wrong_page_content_uses_buffered_photo(self):
        unit = {"current_index": 0, "photos": ["first", "bad", "good"],
                "next_handler": AsyncMock()}
        self.manager._units["id"] = unit
        edit = self.manager.bot.edit_message_media
        edit.side_effect = [BadRequest("wrong type of the web page content"), None]
        await self.manager._gallery_page(AsyncMock(), 1, "id")
        self.assertEqual(unit["photos"], ["first", "good"])
        self.assertEqual(unit["current_index"], 1)
        unit["next_handler"].assert_not_awaited()

    async def test_gallery_skips_rejected_url(self):
        unit = {"current_index": 0, "photos": ["first", "bad"], "next_handler": lambda: "new"}
        self.manager._units["id"] = unit
        edit = self.manager.bot.edit_message_media
        edit.side_effect = [BadRequest("Bad Request: failed to get HTTP URL content"), None]
        await self.manager._gallery_page(AsyncMock(), 1, "id")
        self.assertEqual(edit.await_count, 2)
        self.assertEqual(unit["photos"], ["first", "new"])
        self.assertEqual(unit["current_index"], 1)

    async def test_gallery_broken_feed_has_retry_limit(self):
        unit = {"current_index": 0, "photos": ["first"], "next_handler": lambda: "bad"}
        self.manager._units["id"] = unit
        edit = self.manager.bot.edit_message_media
        edit.side_effect = BadRequest("failed to get HTTP URL content")
        call = AsyncMock()
        await self.manager._gallery_page(call, 1, "id")
        self.assertEqual(edit.await_count, 3)
        self.assertEqual(unit["photos"], ["first"])
        self.assertEqual(unit["current_index"], 0)
        call.answer.assert_awaited_once()

    async def test_gallery_rate_limit_preserves_next_photo(self):
        unit = {"current_index": 0, "photos": ["first", "second"], "next_handler": lambda: "new"}
        self.manager._units["id"] = unit
        edit = self.manager.bot.edit_message_media
        edit.side_effect = RetryAfter()
        await self.manager._gallery_page(AsyncMock(), 1, "id")
        edit.assert_awaited_once()
        self.assertEqual(unit["photos"], ["first", "second"])
        self.assertEqual(unit["current_index"], 0)

    async def test_gallery_empty_or_closed(self):
        self.assertFalse(await self.manager.gallery(123, []))
        await self.manager._load_gallery_photos("closed")
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await self.manager._gallery_slideshow_loop(AsyncMock(), "closed")

    async def test_page_buttons_follow_unit_lifetime(self):
        unit = {"strings": ["a", "b"], "current_index": 0, "photos": ["a", "b"],
                "next_handler": lambda: "c", "on_unload": AsyncMock()}
        self.manager._units["id"] = unit
        for markup in (self.manager._list_markup, self.manager._gallery_markup):
            keyboard = markup("id")
            self.assertEqual(len(keyboard.inline_keyboard[0]), 2)
            self.assertEqual(unit["buttons"][0][1]["args"], (1,))
            self.assertFalse(self.manager._custom_map)
        await self.manager._delete_unit_message(unit_id="id", chat_id=1, message_id=2)
        self.assertFalse(await self.manager._unload_unit("id"))
        unit["on_unload"].assert_awaited_once()

    async def test_error_from_bot_cancels_query(self):
        async def query(bot, uid):
            self.manager._report_inline_error(uid, ValueError("broken markup"))
            await asyncio.Event().wait()

        self.client.inline_query.side_effect = query
        with self.assertRaisesRegex(ValueError, "broken markup"):
            await asyncio.wait_for(self.manager._query_unit("id"), timeout=0.5)
        self.assertFalse(self.manager._error_events)

    async def test_no_feedback_does_not_send_twice(self):
        result = SimpleNamespace(click=AsyncMock(return_value=SimpleNamespace(id=7)))
        self.client.inline_query.return_value = [result]
        wait_for = asyncio.wait_for

        async def fast_timeout(awaitable, timeout):
            return await wait_for(awaitable, timeout=0)

        with patch("asyncio.wait_for", fast_timeout):
            sent = await wait_for(self.manager.form("text", 123), timeout=0.5)
        self.assertEqual(sent.message_id, 7)
        result.click.assert_awaited_once()
        self.assertNotIn("future", self.manager._units[sent.unit_id])

    async def test_unsuccessful_edit_keeps_previous_buttons(self):
        old = [[{"text": "old", "data": "old"}]]
        self.manager._units["id"] = {"buttons": old, "inline_message_id": "chosen"}
        self.manager.bot.edit_message_text.side_effect = BadRequest("message is not modified")
        new = {"text": "new", "callback": AsyncMock()}
        self.assertFalse(await self.manager._edit_unit("text", new, unit_id="id"))
        self.assertEqual(self.manager._units["id"]["buttons"], old)
        self.manager.bot.edit_message_text.side_effect = None
        self.assertTrue(await self.manager._edit_unit("text", new, unit_id="id"))
        self.assertEqual(self.manager._units["id"]["buttons"], [[new]])
        self.assertFalse(self.manager._custom_map)
