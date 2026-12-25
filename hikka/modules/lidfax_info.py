# ©️ Dan Gazizullin, 2021-2023
# This file is a part of Hikka Userbot
# 🌐 https://github.com/hikariatama/Hikka
# You can redistribute it and/or modify it under the terms of the GNU AGPLv3
# 🔑 https://www.gnu.org/licenses/agpl-3.0.html

import getpass
import logging
import os
import platform as lib_platform
from urllib.parse import urlparse

import git
from lidfaxtl.tl.types import Message
from lidfaxtl.utils import get_display_name

from .. import loader, utils, version
from ..inline.types import InlineQuery

logger = logging.getLogger(__name__)


@loader.tds
class LidFaxInfoMod(loader.Module):
    """Show userbot info"""

    strings = {"name": "LidFaxInfo"}

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "custom_message",
                doc=lambda: self.strings("_cfg_cst_msg"),
            ),

            loader.ConfigValue(
                "banner_url",
                "https://x0.at/wGb3.mp4",
                lambda: self.strings("_cfg_banner"),
            ),
            
            loader.ConfigValue(
                "pp_to_banner",
                False,
                validator=loader.validators.Boolean(),
            ),

            loader.ConfigValue(
                "show_lidfax",
                True,
                validator=loader.validators.Boolean(),
            ),
        )

    def _render_info(self, inline: bool) -> str:
        try:
            with git.Repo(os.path.dirname(utils.get_base_dir())) as repo:
                diff = repo.git.log("-1", f"HEAD..origin/{version.branch}", "--oneline")
            upd = (
                self.strings("update_required") if diff else self.strings("up-to-date")
            )
        except Exception:
            upd = ""

        me = '<b><a href="tg://user?id={}">{}</a></b>'.format(
            self._client.hikka_me.id,
            utils.escape_html(get_display_name(self._client.hikka_me)),
        )
        build = utils.get_commit_url()
        _version = f'<i>{".".join(list(map(str, list(version.__version__))))}</i>'
        prefix = f"«<code>{utils.escape_html(self.get_prefix())}</code>»"

        platform = utils.get_named_platform()

        for emoji, icon in [
            ("🍊", "<emoji document_id=5449599833973203438>🧡</emoji>"),
            ("🍇", "<emoji document_id=5449468596952507859>💜</emoji>"),
            ("💨", "<emoji document_id=5368388371842368365>☃️</emoji>"),
            ("😶‍🌫️", "<emoji document_id=5370547013815376328>😶‍🌫️</emoji>"),
            ("❓", "<emoji document_id=5407025283456835913>📱</emoji>"),
            ("🍀", "<emoji document_id=5395325195542078574>🍀</emoji>"),
            ("🦾", "<emoji document_id=5386766919154016047>🦾</emoji>"),
            ("🚂", "<emoji document_id=5359595190807962128>🚂</emoji>"),
            ("🐳", "<emoji document_id=5431815452437257407>🐳</emoji>"),
            ("😊", "<emoji document_id=5463068121269044887>😊</emoji>"),
            ("💻", "<emoji document_id=5292258337058992983>💻</emoji>"),
            ("🕶", "<emoji document_id=5407025283456835913>📱</emoji>"),
            ("🐈‍⬛", "<emoji document_id=6334750507294262724>🐈‍⬛</emoji>"),
            ("✌️", "<emoji document_id=5469986291380657759>✌️</emoji>"),
            ("💎", "<emoji document_id=5449438768404662011>🟣</emoji>"),
            ("🛡", "<emoji document_id=5282731554135615450>🌩</emoji>"),
            ("💘", "<emoji document_id=5452140079495518256>💘</emoji>"),
            ("🌼", "<emoji document_id=5224219153077914783>❤️</emoji>"),
            ("🎡", "<emoji document_id=5226711870492126219>🎡</emoji>"),
            ("🐧", "<emoji document_id=5361541227604878624>🐧</emoji>")
        ]:
            platform = platform.replace(emoji, icon)
        values = {
            "me": me,
            "version": _version,
            "build": build,
            "prefix": prefix,
            "platform": platform,
            "upd": upd,
            "uptime": utils.formatted_uptime(),
            "cpu_usage": utils.get_cpu_usage(),
            "ram_usage": f"{utils.get_ram_usage()} MB",
            "branch": utils.escape_html(version.branch),
            "hostname": utils.escape_html(lib_platform.node()),
            "user": utils.escape_html(getpass.getuser()),
        }
        custom = self.config["custom_message"]
        if custom:
            header = "<b>☃️ LidFax</b>\n" if self.config["show_lidfax"] else ""
            try:
                return header + custom.format(**values)
            except (KeyError, IndexError, ValueError, AttributeError, TypeError):
                # A malformed saved template should still be readable and editable.
                return header + custom

        def icon(document_id, emoji):
            if inline:
                return emoji
            return f"<emoji document_id={document_id}>{emoji}</emoji>"

        lines = []
        if self.config["show_lidfax"]:
            if utils.can_use_custom_emojis(self._client):
                logo = utils.get_platform_emoji()
                lines.extend([utils.remove_html(logo) if inline else logo, ""])
            else:
                lines.extend(["<b>☃️ LidFax</b>", ""])

        lines.extend([
            f'<b>{icon(5373141891321699086, "😎")} {self.strings("owner")}:</b> {me}',
            "",
            f'<b>{icon(5469741319330996757, "💫")} {self.strings("version")}:</b> {_version} {build}',
            f'<b>{icon(5449918202718985124, "🌳")} {self.strings("branch")}:</b> <code>{values["branch"]}</code>',
            upd,
            "",
            f'<b>{icon(5438500423004599348, "⌨️")} {self.strings("prefix")}:</b> {prefix}',
            f'<b>{icon(5451646226975955576, "⌛️")} {self.strings("uptime")}:</b> {values["uptime"]}',
            "",
            f'<b>{icon(5438539112070002676, "⚡️")} {self.strings("cpu_usage")}:</b> <i>~{values["cpu_usage"]} %</i>',
            f'<b>{icon(5424776340341547963, "💼")} {self.strings("ram_usage")}:</b> <i>~{values["ram_usage"]}</i>',
            f"<b>{utils.remove_html(platform) if inline else platform}</b>",
        ])
        return "\n".join(lines)

    @loader.inline_handler()
    async def info(self, _: InlineQuery) -> dict:
        """Send userbot info"""
        text = await utils.run_sync(self._render_info, True)
        result = {
            "title": self.strings("send_info"),
            "description": self.strings("description"),
            "thumb": "https://github.com/hikariatama/Hikka/raw/master/assets/hikka_pfp.png",
        }
        banner = self.config["banner_url"]
        if not banner:
            return {**result, "message": text}
        extension = os.path.splitext(urlparse(banner).path)[1].lower()
        kind = {".mp4": "video", ".gif": "gif"}.get(extension, "photo")
        return {**result, kind: banner, "caption": text}

    @loader.command()
    async def infocmd(self, message: Message):
        banner = self.config["banner_url"]
        if self.config["pp_to_banner"]:
            try:
                photos = await self._client.get_profile_photos("me", limit=1)
                if photos:
                    banner = photos[0]
            except Exception:
                logger.warning("Unable to get profile banner", exc_info=True)

        text = await utils.run_sync(self._render_info, False)
        if banner:
            return await utils.answer_file(message, banner, text)
        return await utils.answer(message, text)

    @loader.command()
    async def lidfaxinfo(self, message: Message):
        await utils.answer(message, self.strings("desc"))

    @loader.command()
    async def setinfo(self, message: Message):
        if not (args := utils.get_args_html(message)):
            return await utils.answer(message, self.strings("setinfo_no_args"))

        self.config["custom_message"] = args
        await utils.answer(message, self.strings("setinfo_success"))

