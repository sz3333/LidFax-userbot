# ©️ Dan Gazizullin, 2021-2023
# This file is a part of Hikka Userbot
# 🌐 https://github.com/hikariatama/Hikka
# You can redistribute it and/or modify it under the terms of the GNU AGPLv3
# 🔑 https://www.gnu.org/licenses/agpl-3.0.html

import asyncio
import collections
import copy
import json
import logging
import os
import time

try:
    import redis
except ImportError as e:
    if "RAILWAY" in os.environ:
        raise e


import typing

from lidfaxtl.errors.rpcerrorlist import ChannelsTooMuchError
from lidfaxtl.tl.types import Message, User

from . import main, utils
from ._json import write_json
from .pointers import (
    BaseSerializingMiddlewareDict,
    BaseSerializingMiddlewareList,
    NamedTupleMiddlewareDict,
    NamedTupleMiddlewareList,
    PointerDict,
    PointerList,
)
from .tl_cache import CustomTelegramClient
from .types import JSONSerializable

__all__ = [
    "Database",
    "PointerList",
    "PointerDict",
    "NamedTupleMiddlewareDict",
    "NamedTupleMiddlewareList",
    "BaseSerializingMiddlewareDict",
    "BaseSerializingMiddlewareList",
]

logger = logging.getLogger(__name__)


class NoAssetsChannel(Exception):
    """Raised when trying to read/store asset with no asset channel present"""


class Database(dict):
    def __init__(self, client: CustomTelegramClient):
        super().__init__()
        self._client: CustomTelegramClient = client
        self._next_revision_call: int = 0
        self._revisions = collections.deque(maxlen=15)
        self._assets: int = None
        self._me: User = None
        self._redis: redis.Redis = None
        self._saving_task: asyncio.Future = None
        self._redis_dirty = False
        self._redis_lock = None

    def __repr__(self):
        return object.__repr__(self)

    def _redis_save_sync(self, payload: str):
        with self._redis.pipeline() as pipe:
            pipe.set(
                str(self._client.tg_id),
                payload,
            )
            pipe.execute()

    async def remote_force_save(self) -> bool:
        """Force save database to remote endpoint without waiting"""
        if not self._redis:
            return False

        if self._redis_lock is None:
            self._redis_lock = asyncio.Lock()
        async with self._redis_lock:
            # Serialize before handing off to the worker thread.
            await utils.run_sync(self._redis_save_sync, json.dumps(self))
        logger.debug("Published db to Redis")
        return True

    async def _redis_save(self) -> bool:
        """Coalesce changes, including ones arriving during a Redis write."""
        try:
            while self._redis_dirty:
                await asyncio.sleep(5)
                self._redis_dirty = False
                try:
                    await self.remote_force_save()
                except Exception:
                    logger.exception("Database save to Redis failed")
                    if not self._redis_dirty:
                        return False
            return True
        finally:
            self._saving_task = None

    async def redis_init(self) -> bool:
        """Init redis database"""
        if REDIS_URI := (
            os.environ.get("REDIS_URL") or main.get_config_key("redis_uri")
        ):
            self._redis = redis.Redis.from_url(REDIS_URI)
            return True
        return False

    async def init(self):
        """Asynchronous initialization unit"""
        if os.environ.get("REDIS_URL") or main.get_config_key("redis_uri"):
            await self.redis_init()

        self._db_file = main.BASE_PATH / f"config-{self._client.tg_id}.json"
        self.read()

        try:
            self._assets, _ = await utils.asset_channel(
                self._client,
                "heroku-assets",
                "🌆 Your LidFax assets will be stored here",
                archive=True,
                avatar="https://raw.githubusercontent.com/sz3333/LidFax-userbot/refs/heads/master/assets/lidfax-assets.png"
            )
        except ChannelsTooMuchError:
            self._assets = None
            logger.error(
                "Can't find and/or create assets folder\n"
                "This may cause several consequences, such as:\n"
                "- Non working assets feature (e.g. notes)\n"
                "- This error will occur every restart\n\n"
                "You can solve this by leaving some channels/groups"
            )

    def read(self):
        """Never replace a database we could not read with an empty one."""
        if self._redis:
            raw = self._redis.get(str(self._client.tg_id))
            if raw is None:
                return
        else:
            try:
                raw = self._db_file.read_bytes()
            except FileNotFoundError:
                logger.debug("Database file not found, creating new one...")
                return

        try:
            data = json.loads(raw)
        except ValueError as e:
            raise RuntimeError("Invalid database JSON, refusing to overwrite it") from e
        if not isinstance(data, dict):
            raise RuntimeError("Expected a JSON object in the database")
        self.update(data)

    def process_db_autofix(self, db: dict) -> bool:
        if not isinstance(db, dict) or not utils.is_serializable(db):
            return False

        for key, value in db.copy().items():
            if not isinstance(key, (str, int)):
                del db[key]
                logger.warning(
                    "DbAutoFix: Dropped key %s, because it is not string or int",
                    key,
                )
                continue

            if not isinstance(value, dict):
                # If value is not a dict (module values), drop it,
                # otherwise it may cause problems
                del db[key]
                logger.warning(
                    "DbAutoFix: Dropped key %s, because it is non-dict, but %s",
                    key,
                    type(value),
                )
                continue

            for subkey in list(value):
                if not isinstance(subkey, (str, int)):
                    del db[key][subkey]
                    logger.warning(
                        (
                            "DbAutoFix: Dropped subkey %s of db key %s, because it is"
                            " not string or int"
                        ),
                        subkey,
                        key,
                    )
                    continue

        return True

    def save(self) -> bool:
        """Save database"""
        if not self.process_db_autofix(self):
            try:
                rev = self._revisions.pop()
                while not self.process_db_autofix(rev):
                    rev = self._revisions.pop()
            except IndexError:
                raise RuntimeError(
                    "Can't find revision to restore broken database from "
                    "database is most likely broken and will lead to problems, "
                    "so its save is forbidden."
                )

            self.clear()
            self.update(rev)

            raise RuntimeError(
                "Rewriting database to the last revision because new one destructed it"
            )

        if self._next_revision_call < time.time():
            self._revisions.append(copy.deepcopy(dict(self)))
            self._next_revision_call = time.time() + 3

        if self._redis:
            self._redis_dirty = True
            if not self._saving_task or self._saving_task.done():
                self._saving_task = asyncio.ensure_future(self._redis_save())
            return True

        try:
            write_json(self._db_file, self)
        except Exception:
            logger.exception("Database save failed!")
            return False

        return True

    async def store_asset(self, message: Message) -> int:
        """
        Save assets
        returns asset_id as integer
        """
        if not self._assets:
            raise NoAssetsChannel("Tried to save asset to non-existing asset channel")

        return (
            (await self._client.send_message(self._assets, message)).id
            if isinstance(message, Message)
            else (
                await self._client.send_message(
                    self._assets,
                    file=message,
                    force_document=True,
                )
            ).id
        )

    async def fetch_asset(self, asset_id: int) -> typing.Optional[Message]:
        """Fetch previously saved asset by its asset_id"""
        if not self._assets:
            raise NoAssetsChannel(
                "Tried to fetch asset from non-existing asset channel"
            )

        asset = await self._client.get_messages(self._assets, ids=[asset_id])

        return asset[0] if asset else None

    def get(
        self,
        owner: str,
        key: str,
        default: typing.Optional[JSONSerializable] = None,
    ) -> JSONSerializable:
        """Get database key"""
        try:
            return self[owner][key]
        except KeyError:
            return default

    def set(self, owner: str, key: str, value: JSONSerializable) -> bool:
        """Set database key"""
        if not isinstance(owner, (str, int)) or not isinstance(key, (str, int)):
            raise RuntimeError("Database owner and key must be strings or integers")

        if not utils.is_serializable(value):
            raise RuntimeError(
                "Attempted to write object of "
                f"{key=} ({type(value)=}) to database. It is not "
                "JSON-serializable value which will cause errors"
            )

        super().setdefault(owner, {})[key] = value
        return self.save()

    def pointer(
        self,
        owner: str,
        key: str,
        default: typing.Optional[JSONSerializable] = None,
        item_type: typing.Optional[typing.Any] = None,
    ) -> typing.Union[JSONSerializable, PointerList, PointerDict]:
        """Get a pointer to database key"""
        value = self.get(owner, key, default)
        if default is not None and type(value) is not type(default):
            raise ValueError(
                f"Can't switch the type of pointer in database (current: {type(value)}, "
                f"requested: {type(default)})"
            )

        if not isinstance(value, (list, dict)):
            if isinstance(value, (str, int, float, type(None))) and item_type is None:
                return value
            raise ValueError(f"Pointer for type {type(value).__name__} is not implemented")

        is_list = isinstance(value, list)
        pointer = (PointerList if is_list else PointerDict)(self, owner, key, default)
        if item_type is None:
            return pointer

        items = value if is_list else value.values()
        if not all(isinstance(item, dict) for item in items):
            raise ValueError("Typed pointer entries must be dictionaries")

        middleware = NamedTupleMiddlewareList if is_list else NamedTupleMiddlewareDict
        return middleware(pointer, item_type)
