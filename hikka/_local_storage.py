"""Saves modules to disk and fetches them if remote storage is not available."""

# ©️ Dan Gazizullin, 2021-2023
# This file is a part of Hikka Userbot
# 🌐 https://github.com/hikariatama/Hikka
# You can redistribute it and/or modify it under the terms of the GNU AGPLv3
# 🔑 https://www.gnu.org/licenses/agpl-3.0.html

import asyncio
import contextlib
import hashlib
import logging
import os
import tempfile
import typing

import requests

from . import utils
from .tl_cache import CustomTelegramClient
from .version import __version__

logger = logging.getLogger(__name__)

MAX_FILESIZE = 1024 * 1024 * 5  # 5 MB
MAX_TOTALSIZE = 1024 * 1024 * 100  # 100 MB


class LocalStorage:
    """Saves modules to disk and fetches them if remote storage is not available."""

    def __init__(self):
        self._path = os.path.join(os.path.expanduser("~"), ".hikka", "modules_cache")
        self._ensure_dirs()

    @property
    def _total_size(self) -> int:
        return sum(os.path.getsize(f.path) for f in os.scandir(self._path))

    def _ensure_dirs(self):
        """Ensures that the local storage directory exists."""
        os.makedirs(self._path, exist_ok=True)

    def _get_path(self, repo: str, module_name: str) -> str:
        return os.path.join(
            self._path,
            hashlib.sha256(f"{repo}_{module_name}".encode()).hexdigest() + ".py",
        )

    def save(self, repo: str, module_name: str, module_code: str):
        """
        Saves module to disk.
        :param repo: Repository name.
        :param module_name: Module name.
        :param module_code: Module source code.
        """
        path = self._get_path(repo, module_name)
        data = module_code.encode("utf-8")
        size = len(data)
        if size > MAX_FILESIZE:
            logger.warning(
                "Module %s from %s is too large (%s bytes) to save to local cache.",
                module_name,
                repo,
                size,
            )
            return

        previous_size = os.path.getsize(path) if os.path.isfile(path) else 0
        if self._total_size - previous_size + size > MAX_TOTALSIZE:
            logger.warning(
                "Local storage is full, cannot save module %s from %s.",
                module_name,
                repo,
            )
            return

        temp = tempfile.NamedTemporaryFile(dir=self._path, delete=False)
        try:
            with temp:
                temp.write(data)
            os.replace(temp.name, path)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temp.name)

        logger.debug("Saved module %s from %s to local cache.", module_name, repo)

    def fetch(self, repo: str, module_name: str) -> typing.Optional[str]:
        """
        Fetches module from disk.
        :param repo: Repository name.
        :param module_name: Module name.
        :return: Module source code or None.
        """
        path = self._get_path(repo, module_name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                return f.read()

        return None


class RemoteStorage:
    def __init__(self, client: CustomTelegramClient):
        self._local_storage = LocalStorage()
        self._client = client

    async def preload(self, urls: typing.List[str]):
        """Preloads modules from remote storage."""
        logger.debug("Preloading modules from remote storage.")
        for url in urls:
            logger.debug("Preloading module %s", url)

            with contextlib.suppress(Exception):
                await self.fetch(url)

            await asyncio.sleep(5)


    @staticmethod
    def _parse_url(url: str) -> typing.Tuple[str, str, str]:
        """
        Parses a URL into a repository and module name.
        :param url: URL to parse.
        :return: Tuple of (url, repo, module_name).
        """
        parts = url.split("/")
        domain = parts[2]
        if domain in {"raw.githubusercontent.com", "github.com"}:
            owner, name = parts[3:5]
            source = parts[5:] if domain == "raw.githubusercontent.com" else parts[6:]
            if source[:2] == ["refs", "heads"]:
                source = source[2:]
            # Include the full path so nested modules and different branches never collide.
            repo = f"git+{owner}/{name}:" + "/".join(source[:-1])
            module_name = os.path.splitext(source[-1])[0]
        else:
            repo, module_name = url.rsplit("/", maxsplit=1)
            repo = repo.strip("/")

        return url, repo, module_name

    async def fetch(self, url: str, auth: typing.Optional[str] = None) -> str:
        """
        Fetches the module from the remote storage.
        :param url: URL to the module.
        :param auth: Optional authentication string in the format "username:password".
        :return: Module source code.
        """
        url, repo, module_name = self._parse_url(url)
        try:
            headers = {
                "User-Agent": "LidFax Userbot",
                "X-Hikka-Version": ".".join(map(str, __version__)),
                "X-Hikka-User": str(self._client.tg_id),
            }
            if commit_sha := await utils.run_sync(utils.get_git_hash):
                headers["X-Hikka-Commit-SHA"] = commit_sha

            r = await utils.run_sync(
                requests.get,
                url,
                auth=(tuple(auth.split(":", 1)) if auth else None),
                headers=headers,
                timeout=(5, 20),
            )
            r.raise_for_status()
        except Exception:
            logger.debug(
                "Can't load module from remote storage. Trying local storage.",
                exc_info=True,
            )
            try:
                module = await utils.run_sync(self._local_storage.fetch, repo, module_name)
            except (OSError, UnicodeError):
                logger.warning("Unable to read cached module", exc_info=True)
                module = None
            if module:
                logger.debug("Module source loaded from local storage.")
                return module
            raise

        source = r.text
        try:
            await utils.run_sync(self._local_storage.save, repo, module_name, source)
        except OSError:
            logger.warning("Unable to cache module %s", module_name, exc_info=True)
        return source
