"""Inline buttons, galleries and other Telegram-Bot-API stuff"""

# ©️ Dan Gazizullin, 2021-2023
# This file is a part of Hikka Userbot
# 🌐 https://github.com/hikariatama/Hikka
# You can redistribute it and/or modify it under the terms of the GNU AGPLv3
# 🔑 https://www.gnu.org/licenses/agpl-3.0.html

import asyncio
import contextlib
import logging
import time
import typing

from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramUnauthorizedError,
)
try:
    from aiogram.exceptions import TelegramConflictError as _TelegramConflictError
except Exception:  # pragma: no cover - compatibility fallback
    _TelegramConflictError = None

# Aliases for legacy names used below
Unauthorized = TelegramUnauthorizedError
TerminatedByOtherGetUpdates = _TelegramConflictError if _TelegramConflictError else type("TerminatedByOtherGetUpdates", (Exception,), {})
from lidfaxtl.errors.rpcerrorlist import InputUserDeactivatedError, YouBlockedUserError
from lidfaxtl.tl.functions.contacts import UnblockRequest
from lidfaxtl.tl.types import Message
from lidfaxtl.utils import get_display_name

from .. import utils
from ..database import Database
from ..tl_cache import CustomTelegramClient
from ..translations import Translator
from .bot_pm import BotPM
from .events import Events
from .form import Form
from .gallery import Gallery
from .list import List
from .query_gallery import QueryGallery
from .token_obtainment import TokenObtainment
from .types import BotInlineMessage, InlineMessage
from .utils import Utils

logger = logging.getLogger(__name__)


class InlineManager(
    Utils,
    Events,
    TokenObtainment,
    Form,
    Gallery,
    QueryGallery,
    List,
    BotPM,
):
    """
    Inline buttons, galleries and other Telegram-Bot-API stuff
    :param client: Telegram client
    :param db: Database instance
    :param allmodules: All modules
    :type client: hikka.tl_cache.CustomTelegramClient
    :type db: hikka.database.Database
    :type allmodules: hikka.loader.Modules
    """

    def __init__(
        self,
        client: CustomTelegramClient,
        db: Database,
        allmodules: "Modules",  # type: ignore  # noqa: F821
    ):
        """Initialize InlineManager to create forms"""
        self._client = client
        self._db = db
        self._allmodules = allmodules
        self.translator: Translator = allmodules.translator

        self._units: typing.Dict[str, dict] = {}
        self._custom_map: typing.Dict[str, callable] = {}
        self.fsm: typing.Dict[str, str] = {}
        self._web_auth_tokens: typing.List[str] = []
        self._error_events: typing.Dict[str, asyncio.Future] = {}

        self._markup_ttl = 60 * 60 * 24
        self.init_complete = False

        self._token = db.get("hikka.inline", "bot_token", False)

        self._me: int = None
        self._name: str = None
        self._dp: Dispatcher = None
        self._task: asyncio.Future = None
        self._cleaner_task: asyncio.Future = None
        self.bot: Bot = None
        self.bot_id: int = None
        self.bot_username: str = None

    async def _cleaner(self):
        """Cleans outdated inline units"""
        while True:
            now = time.time()
            for unit_id, unit in self._units.copy().items():
                if unit.get("ttl", float("inf")) <= now:
                    await self._unload_unit(unit_id)
            for key, callback in self._custom_map.copy().items():
                if callback.setdefault("ttl", now + self._markup_ttl) <= now:
                    self._custom_map.pop(key, None)

            await asyncio.sleep(5)

    async def register_manager(
        self,
        after_break: bool = False,
        ignore_token_checks: bool = False,
    ):
        """
        Register manager
        :param after_break: Loop marker
        :param ignore_token_checks: If `True`, will not check for token
        :type after_break: bool
        :type ignore_token_checks: bool
        :return: None
        :rtype: None
        """
        self._me = self._client.tg_id
        self._name = get_display_name(self._client.hikka_me)

        if not ignore_token_checks:
            is_token_asserted = await self._assert_token()
            if not is_token_asserted:
                self.init_complete = False
                return

        self.init_complete = True

        self.bot = Bot(
            token=self._token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        self._bot = self.bot
        self._dp = Dispatcher()

        try:
            bot_me = await self.bot.get_me()
            self.bot_username = bot_me.username
            self.bot_id = bot_me.id
        except Unauthorized:
            logger.critical("Token expired, revoking...")
            return await self._dp_revoke_token(False)

        try:
            m = await self._client.send_message(self.bot_username, "/start hikka init")
        except (InputUserDeactivatedError, ValueError):
            self._db.set("hikka.inline", "bot_token", None)
            self._token = False

            if not after_break:
                return await self.register_manager(True)

            self.init_complete = False
            return False
        except YouBlockedUserError:
            await self._client(UnblockRequest(id=self.bot_username))
            try:
                m = await self._client.send_message(
                    self.bot_username, "/start hikka init"
                )
            except Exception:
                logger.critical("Can't unblock users bot", exc_info=True)
                return False
        except Exception:
            self.init_complete = False
            logger.critical("Initialization of inline manager failed!", exc_info=True)
            return False

        await self._client.delete_messages(self.bot_username, m)

        self._dp.inline_query.register(
            self._inline_handler,
        )

        self._dp.callback_query.register(
            self._callback_query_handler,
        )

        self._dp.chosen_inline_result.register(
            self._chosen_inline_handler,
        )

        self._dp.message.register(
            self._message_handler,
        )

        old = self.bot.get_updates
        revoke = self._dp_revoke_token

        async def new(*args, **kwargs):
            nonlocal revoke, old
            try:
                return await old(*args, **kwargs)
            except TerminatedByOtherGetUpdates:
                await revoke()
            except Unauthorized:
                logger.critical("Got Unauthorized")
                await self._stop()

        self.bot.get_updates = new

        self._task = asyncio.ensure_future(self._dp.start_polling(self.bot))
        self._cleaner_task = asyncio.ensure_future(self._cleaner())

    async def _stop(self):
        """Stop the bot"""
        # May be called from inside the polling loop itself.
        self.init_complete = False
        for task in (self._task, self._cleaner_task):
            if task is not None:
                task.cancel()

    def pop_web_auth_token(self, token: str) -> bool:
        """
        Check if web confirmation button was pressed
        :param token: Token to check
        :type token: str
        :return: `True` if token was found, `False` otherwise
        :rtype: bool
        """
        if token not in self._web_auth_tokens:
            return False

        self._web_auth_tokens.remove(token)
        return True

    def _report_inline_error(self, unit_id: str, error: Exception):
        pending = self._error_events.get(unit_id)
        if pending is not None and not pending.done():
            pending.set_result(error)

    async def _query_unit(self, unit_id: str):
        """Wait for the client response or an error from the bot answering it."""
        error = asyncio.get_running_loop().create_future()
        query = asyncio.ensure_future(
            self._client.inline_query(self.bot_username, unit_id)
        )
        self._error_events[unit_id] = error
        try:
            done, _ = await asyncio.wait(
                (query, error), timeout=10, return_when=asyncio.FIRST_COMPLETED
            )
            if error in done:
                raise error.result()
            if not done:
                raise asyncio.TimeoutError("Inline query timed out")
            results = query.result()
            if not results:
                raise RuntimeError("No inline query results")
            return results[0]
        finally:
            self._error_events.pop(unit_id, None)
            error.cancel()
            query.cancel()
            await asyncio.gather(query, return_exceptions=True)

    async def _invoke_unit(
        self, unit_id: str, message: typing.Union[Message, int]
    ) -> typing.Union[InlineMessage, BotInlineMessage]:
        unit = self._units[unit_id]
        try:
            result = await self._query_unit(unit_id)
            sent = await result.click(
                utils.get_chat_id(message) if isinstance(message, Message) else message,
                reply_to=message.reply_to_msg_id if isinstance(message, Message) else None,
            )
            unit["chat"] = utils.get_chat_id(sent)
            unit["message_id"] = sent.id
            # The menu is already visible, even if feedback takes several seconds.
            if isinstance(message, Message) and message.out:
                try:
                    await message.delete()
                except Exception:
                    logger.warning("Could not delete inline command", exc_info=True)

            # Feedback may arrive before click() returns or may be disabled entirely.
            if not getattr(sent, "inline_message_id", None):
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(unit["future"].wait(), timeout=10)
            unit.pop("future", None)
            inline_id = unit.get("inline_message_id") or getattr(
                sent, "inline_message_id", None
            )
            unit["inline_message_id"] = inline_id
            unit.setdefault("ttl", time.time() + self._markup_ttl)
            if inline_id:
                return InlineMessage(self, unit_id, inline_id)
            return BotInlineMessage(self, unit_id, unit["chat"], sent.id)
        except (Exception, asyncio.CancelledError):
            self._units.pop(unit_id, None)
            raise
