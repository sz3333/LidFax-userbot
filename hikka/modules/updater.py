# ©️ Dan Gazizullin, 2021-2023
# This file is a part of Hikka Userbot
# 🌐 https://github.com/hikariatama/Hikka
# You can redistribute it and/or modify it under the terms of the GNU AGPLv3
# 🔑 https://www.gnu.org/licenses/agpl-3.0.html

import asyncio
import contextlib
import logging
import os
import subprocess
import sys
import time
import typing

import git
from git import Repo
from lidfaxtl.extensions.html import CUSTOM_EMOJIS
from lidfaxtl.tl.functions.messages import (
    GetDialogFiltersRequest,
    UpdateDialogFilterRequest,
)
from lidfaxtl.tl.types import DialogFilter, Message, TextWithEntities

from .. import loader, main, utils, version
from .._internal import restart
from ..inline.types import InlineCall

logger = logging.getLogger(__name__)


@loader.tds
class UpdaterMod(loader.Module):
    """Updates itself"""

    strings = {"name": "Updater", "up_to_date": "✅ LidFax is up to date"}
    strings_ru = {"up_to_date": "✅ Уже установлена последняя версия LidFax"}
    strings_tm = {"up_to_date": "✅ LidFax-yň iň soňky wersiýasy gurnalan"}
    strings_de = {"up_to_date": "✅ LidFax ist auf dem neuesten Stand"}
    strings_kk = {"up_to_date": "✅ LidFax-тың соңғы нұсқасы орнатылған"}
    strings_ua = {"up_to_date": "✅ Установлено останню версію LidFax"}

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "GIT_ORIGIN_URL",
                "https://github.com/coddrago/LidFax",
                lambda: self.strings("origin_cfg_doc"),
                validator=loader.validators.Link(),
            )
        )

    @loader.command()
    async def restart(self, message: Message):
        args = utils.get_args_raw(message)
        secure_boot = any(trigger in args for trigger in {"--secure-boot", "-sb"})
        try:
            if (
                "-f" in args
                or not self.inline.init_complete
                or not await self.inline.form(
                    message=message,
                    text=self.strings(
                        "secure_boot_confirm" if secure_boot else "restart_confirm"
                    ),
                    reply_markup=[
                        {
                            "text": self.strings("btn_restart"),
                            "callback": self.inline_restart,
                            "args": (secure_boot,),
                        },
                        {"text": self.strings("cancel"), "action": "close"},
                    ],
                )
            ):
                raise
        except Exception:
            await self.restart_common(message, secure_boot)

    async def inline_restart(self, call: InlineCall, secure_boot: bool = False):
        await self.restart_common(call, secure_boot=secure_boot)

    async def process_restart_message(self, msg_obj: typing.Union[InlineCall, Message]):
        self.set(
            "selfupdatemsg",
            (
                msg_obj.inline_message_id
                if hasattr(msg_obj, "inline_message_id")
                else f"{utils.get_chat_id(msg_obj)}:{msg_obj.id}"
            ),
        )

    async def restart_common(
        self,
        msg_obj: typing.Union[InlineCall, Message],
        secure_boot: bool = False,
    ):
        if (
            hasattr(msg_obj, "form")
            and isinstance(msg_obj.form, dict)
            and "uid" in msg_obj.form
            and msg_obj.form["uid"] in self.inline._units
            and "message" in self.inline._units[msg_obj.form["uid"]]
        ):
            message = self.inline._units[msg_obj.form["uid"]]["message"]
        else:
            message = msg_obj

        if secure_boot:
            self._db.set(loader.__name__, "secure_boot", True)

        msg_obj = await utils.answer(
            msg_obj,
            self.strings("restarting_caption").format(
                utils.get_platform_emoji()
                if utils.can_use_custom_emojis(self._client)
                and isinstance(msg_obj, Message)
                else "LidFax"
            ),
        )

        await self.process_restart_message(msg_obj)

        self.set("restart_ts", time.time())

        await self._db.remote_force_save()

        if "LAVHOST" in os.environ:
            os.system("lavhost restart")
            return

        with contextlib.suppress(Exception):
            await main.hikka.web.stop()

        handler = logging.getLogger().handlers[0]
        handler.setLevel(logging.CRITICAL)

        for client in self.allclients:
            # Terminate main loop of all running clients
            # Won't work if not all clients are ready
            if hasattr(message, 'client'):
                # Regular message object
                if client is not message.client:
                    await client.disconnect()
            elif hasattr(message, 'inline_manager'):
                # InlineCall object
                if client is not message.inline_manager._client:
                    await client.disconnect()
            else:
                # Fallback: disconnect all clients except the first one
                if client is not self.allclients[0]:
                    await client.disconnect()

        # Disconnect the current client
        if hasattr(message, 'client'):
            # Regular message object
            await message.client.disconnect()
        elif hasattr(message, 'inline_manager'):
            # InlineCall object
            await message.inline_manager._client.disconnect()
        else:
            # Fallback: disconnect the first client
            await self.allclients[0].disconnect()
        
        restart()

    @staticmethod
    def _update_refs(repo):
        tracking = repo.active_branch.tracking_branch()
        if tracking is None:
            raise ValueError("The current branch has no upstream")
        repo.remote(tracking.remote_name).fetch()
        return repo.head.commit, tracking.commit

    @classmethod
    def _preview_update(cls):
        with Repo(os.path.dirname(utils.get_base_dir())) as repo:
            return cls._update_refs(repo)

    @classmethod
    def _download_update(cls):
        with Repo(os.path.dirname(utils.get_base_dir())) as repo:
            current, upcoming = cls._update_refs(repo)
            if current == upcoming:
                return False, False

            requirements_changed = any(
                "requirements.txt" in (change.a_path, change.b_path)
                for change in current.diff(upcoming)
            )
            repo.git.merge("--ff-only", upcoming.hexsha)
            return True, requirements_changed

    @staticmethod
    def req_common():
        command = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-r",
            os.path.join(os.path.dirname(utils.get_base_dir()), "requirements.txt"),
        ]
        if sys.prefix == sys.base_prefix:
            command.append("--user")
        subprocess.run(command, check=True)

    async def _update_failed(self, message, error):
        logger.exception("LidFax update failed")
        if isinstance(error, git.exc.GitCommandNotFound):
            reason = "Git was not found. Install Git and restart LidFax."
        elif isinstance(error, git.exc.InvalidGitRepositoryError):
            reason = "This installation has no Git checkout. Set up a checkout that tracks the LidFax repository."
        elif isinstance(error, subprocess.CalledProcessError):
            reason = "Dependency installation failed. Check the LidFax log for details."
        else:
            reason = "Check the LidFax log for details."
        await utils.answer(message, f"<b>Update failed.</b> {reason}")

    @loader.command()
    async def update(self, message: Message):
        args = (utils.get_args_raw(message) or "").split()
        if "-f" in args or not self.inline.init_complete:
            await self.inline_update(message)
            return

        if "LAVHOST" in os.environ:
            if not await self.inline.form(
                message=message,
                text=self.strings("no_update"),
                reply_markup=[
                    {"text": self.strings("btn_update"), "callback": self.inline_update},
                    {"text": self.strings("cancel"), "action": "close"},
                ],
            ):
                await self.inline_update(message)
            return

        try:
            current, upcoming = await asyncio.to_thread(self._preview_update)
        except (git.exc.GitError, OSError, ValueError, TypeError) as error:
            await self._update_failed(message, error)
            return

        if current == upcoming:
            await utils.answer(message, self.strings("up_to_date"))
            return

        if not await self.inline.form(
            message=message,
            text=self.strings("update_confirm").format(
                current.hexsha, current.hexsha[:8], upcoming.hexsha, upcoming.hexsha[:8]
            ),
            reply_markup=[
                {"text": self.strings("btn_update"), "callback": self.inline_update},
                {"text": self.strings("cancel"), "action": "close"},
            ],
        ):
            await self.inline_update(message)

    async def inline_update(self, msg_obj: typing.Union[InlineCall, Message]):
        try:
            if "LAVHOST" in os.environ:
                msg_obj = await utils.answer(
                    msg_obj,
                    self.strings("lavhost_update").format(
                        "</b><emoji document_id=5192756799647785066>✌️</emoji><emoji"
                        " document_id=5193117564015747203>✌️</emoji><emoji"
                        " document_id=5195050806105087456>✌️</emoji><emoji"
                        " document_id=5195457642587233944>✌️</emoji><b>"
                        if utils.can_use_custom_emojis(self._client)
                        and isinstance(msg_obj, Message)
                        else "lavHost"
                    ),
                )
                await self.process_restart_message(msg_obj)
                os.system("lavhost update")
                return

            with contextlib.suppress(Exception):
                msg_obj = await utils.answer(msg_obj, self.strings("downloading"))

            changed, req_update = await asyncio.to_thread(self._download_update)
            if not changed:
                await utils.answer(msg_obj, self.strings("up_to_date"))
                return

            with contextlib.suppress(Exception):
                msg_obj = await utils.answer(msg_obj, self.strings("installing"))

            if req_update:
                await asyncio.to_thread(self.req_common)

            await self.restart_common(msg_obj)
        except (
            git.exc.GitError,
            OSError,
            ValueError,
            TypeError,
            subprocess.CalledProcessError,
        ) as error:
            await self._update_failed(msg_obj, error)

    @loader.command()
    async def source(self, message: Message):
        await utils.answer(
            message,
            self.strings("source").format(self.config["GIT_ORIGIN_URL"]),
        )

    async def client_ready(self):
        if self.get("selfupdatemsg") is not None:
            try:
                await self.update_complete()
            except Exception:
                logger.exception("Failed to complete update!")

        if self.get("do_not_create", False):
            return

        try:
            await self._add_folder()
        except Exception:
            logger.exception("Failed to add folder!")
            return

        self.set("do_not_create", True)

    async def _add_folder(self):
        result = await self._client(GetDialogFiltersRequest())
        folders = getattr(result, "filters", result)
        if utils.find_lidfax_folder(folders) is not None:
            return

        try:
            folder_id = (
                max(
                    (folder for folder in folders if hasattr(folder, "id")),
                    key=lambda x: x.id,
                ).id
                + 1
            )
        except ValueError:
            folder_id = 2

        await self._client(
            UpdateDialogFilterRequest(
                folder_id,
                DialogFilter(
                    folder_id,
                    title=TextWithEntities(text="lidf1x", entities=[]),
                    pinned_peers=(
                        [
                            await self._client.get_input_entity(
                                self._client.loader.inline.bot_id
                            )
                        ]
                        if self._client.loader.inline.init_complete
                        else []
                    ),
                    include_peers=[
                        await self._client.get_input_entity(dialog.entity)
                        async for dialog in self._client.iter_dialogs(
                            None,
                            ignore_migrated=True,
                        )
                        if dialog.name
                        in {
                            "lidf1x-logs",
                            "lidf1x-onload",
                            "lidf1x-assets",
                            "lidf1x-backups",
                            "lidf1x-acc-switcher",
                            "silent-tags",
                        }
                        and dialog.is_channel
                        and (
                            dialog.entity.participants_count == 1
                            or dialog.entity.participants_count == 2
                            and dialog.name in {"hikka-logs", "lidf1x-logs", "silent-tags"}
                        )
                        or (
                            self._client.loader.inline.init_complete
                            and dialog.entity.id
                            == self._client.loader.inline.bot_id
                        )
                        or dialog.entity.id
                        in [
                            1554874075,
                            1697279580,
                            1679998924,
                            2410964167,
                        ]  # official heroku chats
                    ],
                    emoticon="🐱",
                    exclude_peers=[],
                    contacts=False,
                    non_contacts=False,
                    groups=False,
                    broadcasts=False,
                    bots=False,
                    exclude_muted=False,
                    exclude_read=False,
                    exclude_archived=False,
                ),
            )
        )
        self._db.set("lidfax.folder", "created_id", folder_id)

    async def update_complete(self):
        logger.debug("Self update successful! Edit message")
        start = self.get("restart_ts")
        try:
            took = round(time.time() - start)
        except Exception:
            took = "n/a"

        msg = self.strings("success").format(utils.ascii_face(), took)
        ms = self.get("selfupdatemsg")

        if ":" in str(ms):
            chat_id, message_id = ms.split(":")
            chat_id, message_id = int(chat_id), int(message_id)
            await self._client.edit_message(chat_id, message_id, msg)
            return

        await self.inline.bot.edit_message_text(
            inline_message_id=ms,
            text=self.inline.sanitise_text(msg),
        )

    async def full_restart_complete(self, secure_boot: bool = False):
        start = self.get("restart_ts")

        try:
            took = round(time.time() - start)
        except Exception:
            took = "n/a"

        self.set("restart_ts", None)

        ms = self.get("selfupdatemsg")
        msg = self.strings(
            "secure_boot_complete" if secure_boot else "full_success"
        ).format(utils.ascii_face(), took)

        if ms is None:
            return

        self.set("selfupdatemsg", None)

        if ":" in str(ms):
            chat_id, message_id = ms.split(":")
            chat_id, message_id = int(chat_id), int(message_id)
            await self._client.edit_message(chat_id, message_id, msg)
            await asyncio.sleep(60)
            await self._client.delete_messages(chat_id, message_id)
            return

        await self.inline.bot.edit_message_text(
            inline_message_id=ms,
            text=self.inline.sanitise_text(msg),
        )
