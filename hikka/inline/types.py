# ©️ Dan Gazizullin, 2021-2023
# This file is a part of Hikka Userbot
# 🌐 https://github.com/hikariatama/Hikka
# You can redistribute it and/or modify it under the terms of the GNU AGPLv3
# 🔑 https://www.gnu.org/licenses/agpl-3.0.html

import logging

from aiogram.types import CallbackQuery
from aiogram.types import InlineQuery as AiogramInlineQuery
from aiogram.types import InlineQueryResultArticle, InputTextMessageContent
from aiogram.types import Message as AiogramMessage

from .. import utils

logger = logging.getLogger(__name__)


class InlineMessage:
    """Aiogram message, sent via inline bot"""

    def __init__(
        self,
        inline_manager: "InlineManager",  # type: ignore  # noqa: F821
        unit_id: str,
        inline_message_id: str,
    ):
        self.inline_message_id = inline_message_id
        self.unit_id = unit_id
        self.inline_manager = inline_manager
        self._units = inline_manager._units
        self.form = (
            {"id": unit_id, **self._units[unit_id]} if unit_id in self._units else {}
        )

    async def edit(self, *args, **kwargs) -> "InlineMessage":
        if "unit_id" in kwargs:
            kwargs.pop("unit_id")

        if "inline_message_id" in kwargs:
            kwargs.pop("inline_message_id")

        return await self.inline_manager._edit_unit(
            *args,
            unit_id=self.unit_id,
            inline_message_id=self.inline_message_id,
            **kwargs,
        )

    async def delete(self) -> bool:
        return await self.inline_manager._delete_unit_message(
            self,
            unit_id=self.unit_id,
        )

    async def unload(self) -> bool:
        return await self.inline_manager._unload_unit(unit_id=self.unit_id)


class BotInlineMessage:
    """Aiogram message, sent through inline bot itself"""

    def __init__(
        self,
        inline_manager: "InlineManager",  # type: ignore  # noqa: F821
        unit_id: str,
        chat_id: int,
        message_id: int,
    ):
        self.chat_id = chat_id
        self.unit_id = unit_id
        self.inline_manager = inline_manager
        self.message_id = message_id
        self._units = inline_manager._units
        self.form = (
            {"id": unit_id, **self._units[unit_id]} if unit_id in self._units else {}
        )

    async def edit(self, *args, **kwargs) -> "BotMessage":
        if "unit_id" in kwargs:
            kwargs.pop("unit_id")

        if "message_id" in kwargs:
            kwargs.pop("message_id")

        if "chat_id" in kwargs:
            kwargs.pop("chat_id")

        return await self.inline_manager._edit_unit(
            *args,
            unit_id=self.unit_id,
            chat_id=self.chat_id,
            message_id=self.message_id,
            **kwargs,
        )

    async def delete(self) -> bool:
        return await self.inline_manager._delete_unit_message(
            self,
            unit_id=self.unit_id,
            chat_id=self.chat_id,
            message_id=self.message_id,
        )

    async def unload(self, *args, **kwargs) -> bool:
        if "unit_id" in kwargs:
            kwargs.pop("unit_id")

        return await self.inline_manager._unload_unit(
            *args,
            unit_id=self.unit_id,
            **kwargs,
        )


class InlineCall(CallbackQuery, InlineMessage):
    """Modified version of classic aiogram `CallbackQuery`"""

    def __init__(
        self,
        call: CallbackQuery,
        inline_manager: "InlineManager",  # type: ignore  # noqa: F821
        unit_id: str,
    ):
        # Initialize CallbackQuery with actual data from call
        super().__init__(
            id=call.id,
            from_user=call.from_user,
            chat_instance=call.chat_instance,
            message=getattr(call, 'message', None),
            inline_message_id=getattr(call, 'inline_message_id', None),
            data=getattr(call, 'data', None),
            game_short_name=getattr(call, 'game_short_name', None),
        )

        # Use object.__setattr__ to bypass frozen model restriction for all attributes
        object.__setattr__(self, 'original_call', call)
        
        # Set InlineMessage attributes using object.__setattr__ to bypass frozen restriction
        inline_message_id = getattr(call, 'inline_message_id', None)
        object.__setattr__(self, 'inline_message_id', inline_message_id)
        object.__setattr__(self, 'unit_id', unit_id)
        object.__setattr__(self, 'inline_manager', inline_manager)
        object.__setattr__(self, '_units', inline_manager._units)
        
        # Set form attribute
        form = (
            {"id": unit_id, **inline_manager._units[unit_id]} if unit_id in inline_manager._units else {}
        )
        object.__setattr__(self, 'form', form)

    async def answer(self, text: str = None, show_alert: bool = False, url: str = None, cache_time: int = 0):
        """Override answer method to properly bind to bot instance"""
        if hasattr(self, 'inline_manager') and self.inline_manager.bot:
            return await self.inline_manager.bot.answer_callback_query(
                callback_query_id=self.id,
                text=text,
                show_alert=show_alert,
                url=url,
                cache_time=cache_time
            )
        else:
            # Fallback to original call's answer method
            return await self.original_call.answer(text, show_alert=show_alert, url=url, cache_time=cache_time)


class BotInlineCall(CallbackQuery, BotInlineMessage):
    """Modified version of classic aiogram `CallbackQuery`"""

    def __init__(
        self,
        call: CallbackQuery,
        inline_manager: "InlineManager",  # type: ignore  # noqa: F821
        unit_id: str,
    ):
        # Initialize CallbackQuery with actual data from call
        super().__init__(
            id=call.id,
            from_user=call.from_user,
            chat_instance=call.chat_instance,
            message=getattr(call, 'message', None),
            inline_message_id=getattr(call, 'inline_message_id', None),
            data=getattr(call, 'data', None),
            game_short_name=getattr(call, 'game_short_name', None),
        )

        # Use object.__setattr__ to bypass frozen model restriction for all attributes
        object.__setattr__(self, 'original_call', call)
        
        # Set BotInlineMessage attributes using object.__setattr__ to bypass frozen restriction
        chat_id = call.message.chat.id if call.message else None
        message_id = call.message.message_id if call.message else None
        object.__setattr__(self, 'chat_id', chat_id)
        object.__setattr__(self, 'unit_id', unit_id)
        object.__setattr__(self, 'inline_manager', inline_manager)
        object.__setattr__(self, 'message_id', message_id)
        object.__setattr__(self, '_units', inline_manager._units)
        
        # Set form attribute
        form = (
            {"id": unit_id, **inline_manager._units[unit_id]} if unit_id in inline_manager._units else {}
        )
        object.__setattr__(self, 'form', form)

    async def answer(self, text: str = None, show_alert: bool = False, url: str = None, cache_time: int = 0):
        """Override answer method to properly bind to bot instance"""
        if hasattr(self, 'inline_manager') and self.inline_manager.bot:
            return await self.inline_manager.bot.answer_callback_query(
                callback_query_id=self.id,
                text=text,
                show_alert=show_alert,
                url=url,
                cache_time=cache_time
            )
        else:
            # Fallback to original call's answer method
            return await self.original_call.answer(text, show_alert=show_alert, url=url, cache_time=cache_time)


class InlineUnit:
    """InlineManager extension type. For internal use only"""

    def __init__(self):
        """Made just for type specification"""


class BotMessage(AiogramMessage):
    """Modified version of original Aiogram Message"""

    def __init__(self):
        super().__init__()


class InlineQuery(AiogramInlineQuery):
    """Modified version of original Aiogram InlineQuery"""

    def __init__(self, inline_query: AiogramInlineQuery):
        super().__init__(
            id=inline_query.id,
            from_user=inline_query.from_user,
            query=inline_query.query,
            offset=inline_query.offset,
            chat_type=getattr(inline_query, 'chat_type', None),
            location=getattr(inline_query, 'location', None),
        )

        # aiogram 3 freezes Telegram models. Keep the source bot for answer().
        self.as_(inline_query.bot)
        parts = inline_query.query.split(maxsplit=1)
        object.__setattr__(self, "inline_query", inline_query)
        object.__setattr__(self, "args", parts[1] if len(parts) > 1 else "")

    @staticmethod
    def _get_res(title: str, description: str, thumb_url: str) -> list:
        return [
            InlineQueryResultArticle(
                id=utils.rand(20),
                title=title,
                description=description,
                input_message_content=InputTextMessageContent(
                    message_text="😶‍🌫️ <i>There is nothing here...</i>",
                    parse_mode="HTML",
                ),
                thumbnail_url=thumb_url,
                thumbnail_width=128,
                thumbnail_height=128,
            )
        ]

    async def e400(self):
        await self.answer(
            self._get_res(
                "🚫 400",
                (
                    "Bad request. You need to pass right arguments, follow module's"
                    " documentation"
                ),
                "https://img.icons8.com/color/344/swearing-male--v1.png",
            ),
            cache_time=0,
        )

    async def e403(self):
        await self.answer(
            self._get_res(
                "🚫 403",
                "You have no permissions to access this result",
                "https://img.icons8.com/external-wanicon-flat-wanicon/344/external-forbidden-new-normal-wanicon-flat-wanicon.png",
            ),
            cache_time=0,
        )

    async def e404(self):
        await self.answer(
            self._get_res(
                "🚫 404",
                "No results found",
                "https://img.icons8.com/external-justicon-flat-justicon/344/external-404-error-responsive-web-design-justicon-flat-justicon.png",
            ),
            cache_time=0,
        )

    async def e426(self):
        await self.answer(
            self._get_res(
                "🚫 426",
                "You need to update Hikka before sending this request",
                "https://img.icons8.com/fluency/344/approve-and-update.png",
            ),
            cache_time=0,
        )

    async def e500(self):
        await self.answer(
            self._get_res(
                "🚫 500",
                "Internal userbot error while processing request. More info in logs",
                "https://img.icons8.com/external-vitaliy-gorbachev-flat-vitaly-gorbachev/344/external-error-internet-security-vitaliy-gorbachev-flat-vitaly-gorbachev.png",
            ),
            cache_time=0,
        )