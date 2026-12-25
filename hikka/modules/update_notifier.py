# пасхалка
# ©️ Dan Gazizullin, 2021-2023
# This file is a part of Hikka Userbot
# 🌐 https://github.com/hikariatama/Hikka
# You can redistribute it and/or modify it under the terms of the GNU AGPLv3
# 🔑 https://www.gnu.org/licenses/agpl-3.0.html

import contextlib
import logging
from pathlib import Path

import git

from .. import loader, utils
from ..inline.types import InlineCall
from ..types import Message

logger = logging.getLogger(__name__)


@loader.tds
class UpdateNotifier(loader.Module):
    """Tracks latest LidFax releases, and notifies you, if update is required"""

    strings = {"name": "UpdateNotifier"}

    def __init__(self):
        self._notified = None
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "disable_notifications",
                doc=lambda: self.strings("_cfg_doc_disable_notifications"),
                validator=loader.validators.Boolean(),
            )
        )

    @staticmethod
    def _check_update():
        """Fetch once and pin both ends of the comparison for this notification."""
        try:
            with git.Repo(Path(utils.get_base_dir()).parent) as repo:
                tracking = repo.active_branch.tracking_branch()
                if tracking is None:
                    return None
                repo.remote(tracking.remote_name).fetch(kill_after_timeout=30)
                current = repo.head.commit.hexsha
                latest = tracking.commit.hexsha
                if current == latest:
                    return None
                changes = repo.git.log("--oneline", f"{current}..{latest}").splitlines()
                if changes:
                    return current, latest, changes
        except (git.exc.GitError, OSError, ValueError, TypeError):
            logger.debug("Unable to check for updates", exc_info=True)
        return None

    def _format_changelog(self, changes):
        lines = []
        for change in changes[:10]:
            commit, _, subject = change.partition(" ")
            if len(subject) > 60:
                subject = subject[:59] + "…"
            lines.append(f"<b>{commit}</b>: <i>{utils.escape_html(subject)}</i>")
        result = "\n".join(lines)
        if len(changes) > 10:
            result += self.strings("more").format(len(changes) - 10)
        return result

    async def client_ready(self):
        if not await utils.run_sync(utils.get_git_hash):
            raise loader.SelfUnload("Git history unavailable")

        self._markup = lambda: self.inline.generate_markup(
            [
                {"text": self.strings("update"), "data": "heroku/update"},
                {"text": self.strings("ignore"), "data": "heroku/ignore_upd"},
            ]
        )

    @loader.loop(interval=60, autostart=True)
    async def poller(self):
        if self.config["disable_notifications"]:
            return

        update = await utils.run_sync(self._check_update)
        if not update:
            return

        current, latest, changes = update
        if latest in (self.get("ignore_permanent"), self._notified):
            return

        link = f"https://github.com/sz3333/LidFax-userbot/compare/{current}...{latest}"
        message = await self.inline.bot.send_animation(
            self.tg_id,
            "https://t.me/hikari_assets/71",
            caption=self.strings("update_required").format(
                current[:6],
                f'<a href="{link}">{latest[:6]}</a>',
                self._format_changelog(changes),
            ),
            reply_markup=self._markup(),
        )
        self._notified = latest
        await self._delete_all_upd_messages()
        self.set("upd_msg", message.message_id)
        self.set("notified_commit", latest)

    async def _delete_all_upd_messages(self):
        for client in self.allclients:
            with contextlib.suppress(Exception):
                await client.loader.inline.bot.delete_message(
                    client.tg_id,
                    client.loader.db.get("UpdateNotifier", "upd_msg"),
                )

    @loader.callback_handler()
    async def update(self, call: InlineCall):
        """Process update buttons clicks"""
        if call.data not in {"heroku/update", "heroku/ignore_upd"}:
            return

        if call.data == "heroku/ignore_upd":
            latest = self._notified or self.get("notified_commit")
            if not latest:
                update = await utils.run_sync(self._check_update)
                if not update:
                    await call.answer()
                    return
                latest = update[1]
            self.set("ignore_permanent", latest)
            await call.answer(self.strings("latest_disabled"))
            return

        await self._delete_all_upd_messages()

        with contextlib.suppress(Exception):
            await call.delete()

        await self.invoke("update", "-f", peer=self.inline.bot_username)

    @loader.command()
    async def changelog(self, message: Message):
        """Shows the changelog of the last major update"""
        path = Path(utils.get_base_dir()).parent / "CHANGELOG.md"
        content = path.read_text(encoding="utf-8")
        sections = content.split("\n## ", 2)
        changelog = utils.escape_html(sections[1 if len(sections) > 1 else 0].strip())

        await utils.answer(message, self.strings('changelog').format(changelog))
