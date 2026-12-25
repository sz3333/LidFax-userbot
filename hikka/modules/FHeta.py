from __future__ import annotations

__version__ = (9, 5, 2)

# meta developer: @NFModules
# meta pic: https://raw.githubusercontent.com/Fixyres/FModules/refs/heads/main/assets/FHeta/logo.png
# meta banner: https://raw.githubusercontent.com/Fixyres/FModules/refs/heads/main/assets/FHeta/logo.png
# scope: hikka_min 1.6.3
# requires: cryptography

# ©️ Fixyres, 2024-2030
# 🌐 https://github.com/Fixyres/FModules
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
# 🔑 http://www.apache.org/licenses/LICENSE-2.0

import asyncio
import base64
import contextlib
import hashlib
import importlib
import json
import logging.handlers
import re
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import aiohttp
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

try:
    import telethon
except ImportError:
    try:
        import hikkatl as telethon
    except ImportError:
        import ataraxiatl as telethon

from .. import loader, utils


class FHetaAPI:
    def __init__(self, main: FHeta) -> None:
        self.main = main
        self.session: aiohttp.ClientSession | None = None

    async def connect(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession()
        return self.session

    async def send(
        self, method: str, path: str, timeout: float = 10, retry: bool = True, raw: bool = False, **kwargs: Any
    ) -> tuple[int, Any]:
        session = await self.connect()
        try:
            async with session.request(
                method,
                f"https://api.fixyres.com/v1/{path}",
                headers={
                    "X-FHeta": ".".join(map(str, __version__)),
                    "X-Userbot": self.main.userbot,
                    **({"Authorization": f"Bearer {self.main.token}"} if self.main.token else {}),
                },
                timeout=aiohttp.ClientTimeout(total=timeout),
                **kwargs,
            ) as response:
                if response.status == 401 and retry and await self.main.refresh_token():
                    return await self.send(method, path, timeout, False, raw, **kwargs)
                if response.status == 204:
                    return 204, {}
                if raw:
                    return response.status, await response.text()
                return response.status, await response.json(content_type=None)
        except (TimeoutError, aiohttp.ClientError, ValueError):
            return 0, None

    async def call(self, method: str, path: str, timeout: float = 10, retry: bool = True, **kwargs: Any) -> Any:
        status, body = await self.send(method, path, timeout, retry, **kwargs)
        return body if 0 < status < 300 else None


class FHetaSign:
    def create(self) -> bytes:
        return Ed25519PrivateKey.generate().private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())

    def public(self, seed: bytes) -> bytes:
        return Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

    def sign(self, seed: bytes, message: bytes) -> bytes:
        return Ed25519PrivateKey.from_private_bytes(seed).sign(message)

    def verify(self, public: bytes, message: bytes, signature: bytes) -> bool:
        try:
            Ed25519PublicKey.from_public_bytes(public).verify(signature, message)
        except (InvalidSignature, ValueError):
            return False
        return True

    def encode(self, raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def decode(self, value: str) -> bytes:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class FHetaUI:
    def __init__(self, main: FHeta) -> None:
        self.main = main

    def emoji(self, key: str) -> str:
        return self.main.THEMES[self.main.config["theme"]][key]

    def text(self, value: Any) -> str:
        if isinstance(value, dict):
            return value.get(self.main.strings["lang"]) or value.get("doc") or next(iter(value.values()), "")
        return value or ""

    def format(self, data: dict[str, Any]) -> str:
        if data.get("kind") == "collection":
            return self.collection(data)
        name = utils.escape_html(data.get("name") or "")
        author = utils.escape_html(data.get("author") or "???")
        text = f"{self.emoji('module')} <code>{name}</code> <b>{self.main.strings['author']}</b> <code>{author}</code>"
        if data.get("version"):
            text += f" (<code>v{utils.escape_html(data['version'])}</code>)"
        description = self.text(data.get("description"))
        if description:
            text += f"\n\n{self.emoji('description')} <b>{self.main.strings['description']}:</b>\n<blockquote expandable>{utils.escape_html(description)}</blockquote>"
        text += self.render(data.get("commands") or [], "cmd", 3700 - len(re.sub(r"<[^>]+>", "", text)))
        text += self.render(data.get("placeholders") or [], "ph", 3700 - len(re.sub(r"<[^>]+>", "", text)))
        return text

    def collection(self, data: dict[str, Any]) -> str:
        owner = data.get("owner") or {}
        who = f"@{owner['username']}" if owner.get("username") else owner.get("name") or "???"
        text = (
            f"{self.emoji('modules_list')} <b>{self.main.strings['collection']}</b> "
            f"<code>{utils.escape_html(data.get('name') or '')}</code> "
            f"<b>{self.main.strings['author']}</b> <code>{utils.escape_html(who)}</code>"
        )
        if data.get("description"):
            text += f"\n\n{self.emoji('description')} <b>{self.main.strings['description']}:</b>\n<blockquote expandable>{utils.escape_html(data['description'])}</blockquote>"
        lines = [
            f"<code>{utils.escape_html(item.get('name') or '')}</code> <b>{self.main.strings['author']}</b> <code>{utils.escape_html(item.get('author') or '???')}</code>"
            for item in data.get("modules", [])[:40]
        ]
        return (
            text
            + f"\n\n{self.emoji('module')} <b>{self.main.strings['modules']}:</b>\n<blockquote expandable>{chr(10).join(lines)}</blockquote>"
        )

    def render(self, items: list[dict[str, Any]], kind: str, limit: int) -> str:
        if not items:
            return ""
        lines = []
        more = "morecommands" if kind == "cmd" else "moreplaceholders"
        for index, item in enumerate(items):
            description = self.text(item.get("description"))
            description = utils.escape_html(description).split("\n")[0] if description else ""
            name = utils.escape_html(item.get("name") or "")
            if item.get("inline"):
                shown = f"@{self.main.inline.bot_username} {name}"
            elif kind == "ph":
                shown = f"{{{name}}}"
            else:
                shown = f"{self.main.get_prefix()}{name}"
            row = f"<code>{shown}</code> {description}".strip()
            extra = f"<i>{self.main.strings[more].format(remaining=len(items) - index)}</i>"
            if len(re.sub(r"<[^>]+>", "", "\n".join(lines + [row, extra]))) > limit and index > 0:
                lines.append(extra)
                break
            lines.append(row)
        title = "commands" if kind == "cmd" else "placeholders"
        return f"\n\n{self.emoji('command' if kind == 'cmd' else 'placeholder')} <b>{self.main.strings[title]}:</b>\n<blockquote expandable>{chr(10).join(lines)}</blockquote>"

    def buttons(self, index: int, modules: list[dict[str, Any]], query: str) -> list[list[dict[str, Any]]]:
        data = modules[index]
        buttons = [
            [
                {"text": self.main.strings["query"], "copy": query},
                {
                    "text": self.main.strings["install"],
                    "callback": self.main.install,
                    "args": (index, modules, query),
                },
                {
                    "text": self.main.strings["app"],
                    "url": f"https://t.me/FHeta_app?startapp={data.get('kind', 'module')}_{data['id']}",
                },
            ],
            [
                {
                    "text": f"↑ {data.get('likes', 0)}",
                    "callback": self.main.rate,
                    "args": ("like", index, modules, query),
                },
                {
                    "text": f"↓ {data.get('dislikes', 0)}",
                    "callback": self.main.rate,
                    "args": ("dislike", index, modules, query),
                },
            ],
        ]
        if len(modules) > 1:
            buttons[-1].insert(
                1,
                {
                    "text": self.main.strings["counter"].format(idx=index + 1, total=len(modules)),
                    "callback": self.main.show,
                    "args": (index, modules, query),
                },
            )
            navigation = []
            if index > 0:
                navigation.append({"text": "←", "callback": self.main.navigate, "args": (index - 1, modules, query)})
            if index < len(modules) - 1:
                navigation.append({"text": "→", "callback": self.main.navigate, "args": (index + 1, modules, query)})
            buttons.append(navigation)
        return buttons

    def title(self, index: int, data: dict[str, Any]) -> str:
        if data.get("kind") == "collection":
            owner = data.get("owner") or {}
            who = f"@{owner['username']}" if owner.get("username") else owner.get("name") or "???"
            return f"{index + 1}. {self.main.strings['collection']} {data.get('name')} by {who}"
        return f"{index + 1}. {data.get('name')} by {data.get('author') or '???'}"

    def pagination(
        self, modules: list[dict[str, Any]], query: str, page: int, current: int
    ) -> list[list[dict[str, Any]]]:
        buttons = [
            [
                {
                    "text": self.title(index, modules[index]),
                    "callback": self.main.navigate,
                    "args": (index, modules, query),
                }
            ]
            for index in range(page * 8, min(page * 8 + 8, len(modules)))
        ]
        navigation = []
        if page > 0:
            navigation.append({"text": "←", "callback": self.main.page, "args": (page - 1, modules, query, current)})
        if page < (len(modules) + 7) // 8 - 1:
            navigation.append({"text": "→", "callback": self.main.page, "args": (page + 1, modules, query, current)})
        if navigation:
            buttons.append(navigation)
        buttons.append([{"text": "✘", "callback": self.main.navigate, "args": (current, modules, query)}])
        return buttons


@loader.tds
class FHeta(loader.Module):
    """Module for searching modules and collections! Watch all FHeta news in @NFHeta_Updates!"""

    strings = {
        "name": "FHeta",
        "lang": "en",
        "author": "by",
        "description": "Description",
        "commands": "Commands",
        "placeholders": "Placeholders",
        "morecommands": "...and {remaining} more commands.",
        "moreplaceholders": "...and {remaining} more placeholders.",
        "list": "All found:",
        "search": "Searching for {query}...",
        "noquery": "You didn't enter a search query, example: {prefix}fheta your query",
        "notfound": "Nothing found for query {query}.",
        "toolong": "Your query is too big, please try reducing it to 168 characters.",
        "added": "✔ Rating submitted!",
        "changed": "✔ Rating has been changed!",
        "deleted": "✔ Rating deleted!",
        "prompt": "Enter a query to search.",
        "hint": "Name, command, description, author.",
        "retry": "Try another query.",
        "query": "Query",
        "install": "Install",
        "counter": "{idx}/{total}",
        "app": "Open",
        "collection": "Collection",
        "modules": "Modules",
        "installedall": "{done} of {total} modules successfully installed!",
        "success": "✔ Module successfully installed!",
        "error": "✘ Error, perhaps the module is broken!",
        "overwrite": "✘ Error, module tried to overwrite built-in module!",
        "dependency": "✘ Dependencies installation error!",
        "unsigned": "✘ Module signature not confirmed, update FHeta and try again!",
        "doctheme": "Theme for emojis.",
        "channel": "This is the channel with all updates in FHeta!",
        "install_via_fheta": "Enable Install via FHeta?",
        "sign_accept": "Sign",
        "sign_reject": "Reject",
        "sign_reason": "Why you reject it",
        "sign_note": "Comment, can be empty",
        "sign_signed": "You signed {name}.",
        "sign_rejected": "You rejected {name}.",
        "sign_yours": "Comment",
        "sign_cause": "Reason",
        "sign_mismatch": "Hash does not match the server, do not sign and tell the other admins",
        "sign_failed": "Signature not accepted ({error})",
        "sign_decided": "The review is already closed",
        "sign_twice": "You already voted on it.",
        "sign_empty": "You cannot reject without a reason",
        "sign_conflict": "The server has another signing key of yours. Reset it in the FHeta app in Admin, Team and FHeta will make a new one",
    }

    strings_ru = {
        "_cls_doc": "Модуль для поиска модулей и коллекций! Следите за всеми новостями FHeta в @NFHeta_Updates!",
        "lang": "ru",
        "author": "от",
        "description": "Описание",
        "commands": "Команды",
        "placeholders": "Плейсхолдеры",
        "morecommands": "...и еще {remaining} команд.",
        "moreplaceholders": "...и еще {remaining} плейсхолдеров.",
        "list": "Всё найденное:",
        "search": "Поиск по запросу {query}...",
        "noquery": "Вы не ввели запрос для поиска, пример: {prefix}fheta ваш запрос",
        "notfound": "Ничего не найдено по запросу {query}.",
        "toolong": "Ваш запрос слишком большой, пожалуйста, сократите его до 168 символов.",
        "added": "✔ Оценка добавлена!",
        "changed": "✔ Оценка изменена!",
        "deleted": "✔ Оценка удалена!",
        "prompt": "Введите запрос для поиска.",
        "hint": "Название, команда, описание, автор.",
        "retry": "Попробуйте другой запрос.",
        "query": "Запрос",
        "install": "Установить",
        "counter": "{idx}/{total}",
        "app": "Открыть",
        "collection": "Коллекция",
        "modules": "Модули",
        "installedall": "{done} из {total} модулей успешно установлены!",
        "success": "✔ Модуль успешно установлен!",
        "error": "✘ Ошибка, возможно, модуль сломан!",
        "overwrite": "✘ Ошибка, модуль пытался перезаписать встроенный модуль!",
        "dependency": "✘ Ошибка установки зависимостей!",
        "unsigned": "✘ Подпись модуля не подтверждена, обновите FHeta и попробуйте ещё раз!",
        "doctheme": "Тема для эмодзи.",
        "channel": "Это канал со всеми обновлениями в FHeta!",
        "install_via_fheta": "Включить Install via FHeta?",
        "sign_accept": "Подписать",
        "sign_reject": "Отклонить",
        "sign_reason": "Почему отклоняешь",
        "sign_note": "Комментарий, можно пусто",
        "sign_signed": "Ты подписал {name}.",
        "sign_rejected": "Ты отклонил {name}.",
        "sign_yours": "Комментарий",
        "sign_cause": "Причина",
        "sign_mismatch": "Хеш не совпал с сервером, не подписывай и напиши остальным админам",
        "sign_failed": "Подпись не принята ({error})",
        "sign_decided": "Проверка уже закрыта",
        "sign_twice": "Ты уже голосовал.",
        "sign_empty": "Без причины отклонить нельзя",
        "sign_conflict": "На сервере у тебя другой ключ подписи. Сбрось его в апке FHeta в Админке, Команда, и FHeta создаст новый",
    }

    strings_ua = {
        "_cls_doc": "Модуль для пошуку модулів і колекцій! Слідкуйте за всіма новинами FHeta в @NFHeta_Updates!",
        "lang": "ua",
        "author": "від",
        "description": "Опис",
        "commands": "Команды",
        "placeholders": "Плейсхолдери",
        "morecommands": "...і ще {remaining} команд.",
        "moreplaceholders": "...і ще {remaining} плейсхолдерів.",
        "list": "Все знайдене:",
        "search": "Пошук за запитом {query}...",
        "noquery": "Ви не ввели запит для пошуку, приклад: {prefix}fheta ваш запит",
        "notfound": "Нічого не знайдено за запитом {query}.",
        "toolong": "Ваш запит занадто великий, будь ласка, скоротіть його до 168 символів.",
        "added": "✔ Оцінку додано!",
        "changed": "✔ Оцінку змінено!",
        "deleted": "✔ Оцінку видалено!",
        "prompt": "Введіть запит для пошуку.",
        "hint": "Назва, команда, опис, автор.",
        "retry": "Спробуйте інший запит.",
        "query": "Запит",
        "install": "Встановити",
        "counter": "{idx}/{total}",
        "app": "Відкрити",
        "collection": "Колекція",
        "modules": "Модулі",
        "installedall": "{done} з {total} модулів успішно встановлено!",
        "success": "✔ Модуль успішно встановлено!",
        "error": "✘ Помилка, можливо, модуль поламаний!",
        "overwrite": "✘ Помилка, модуль намагався перезаписати вбудований модуль!",
        "dependency": "✘ Помилка встановлення залежностей!",
        "unsigned": "✘ Підпис модуля не підтверджено, оновіть FHeta і спробуйте ще раз!",
        "doctheme": "Тема для емодзі.",
        "channel": "Це канал з усіма оновленнями в FHeta!",
        "install_via_fheta": "Увімкнути Install via FHeta?",
        "sign_accept": "Підписати",
        "sign_reject": "Відхилити",
        "sign_reason": "Чому відхиляєш",
        "sign_note": "Коментар, можна порожньо",
        "sign_signed": "Ти підписав {name}.",
        "sign_rejected": "Ти відхилив {name}.",
        "sign_yours": "Коментар",
        "sign_cause": "Причина",
        "sign_mismatch": "Хеш не збігся з сервером, не підписуй і напиши іншим адмінам",
        "sign_failed": "Підпис не прийнято ({error})",
        "sign_decided": "Перевірку вже закрито",
        "sign_twice": "Ти вже голосував.",
        "sign_empty": "Без причини відхилити не можна",
        "sign_conflict": "На сервері в тебе інший ключ підпису. Скинь його в апці FHeta в Адмінці, Команда, і FHeta створить новий",
    }

    strings_kz = {
        "_cls_doc": "Модульдер мен жинақтарды іздеу модулі! FHeta барлық жаңалықтарын @NFHeta_Updates арнасында қадағалаңыз!",
        "lang": "kz",
        "author": "авторы",
        "description": "Сипаттама",
        "commands": "Командалар",
        "placeholders": "Плейсхолдерлер",
        "morecommands": "...және тағы {remaining} команда.",
        "moreplaceholders": "...және тағы {remaining} плейсхолдер.",
        "list": "Барлық табылғандар:",
        "search": "{query} сұрауы бойынша іздеу...",
        "noquery": "Сіз іздеу сұрауын енгізбедіңіз, мысал: {prefix}fheta сіздің сұрауыңыз",
        "notfound": "{query} сұрауы бойынша ештеңе табылмады.",
        "toolong": "Сіздің сұрауыңыз тым үлкен, оны 168 таңбаға до қысқартыңыз.",
        "added": "✔ Бағалау қосылды!",
        "changed": "✔ Бағалау өзгертілді!",
        "deleted": "✔ Бағалау жойылды!",
        "prompt": "Іздеу үшін сұрау енгізіңіз.",
        "hint": "Атауы, команда, сипаттама, автор.",
        "retry": "Басқа сұрауды қолданып көріңіз.",
        "query": "Сұрау",
        "install": "Орнату",
        "counter": "{idx}/{total}",
        "app": "Ашу",
        "collection": "Жинақ",
        "modules": "Модульдер",
        "installedall": "{total} модульдің {done} сәтті орнатылды!",
        "success": "✔ Модуль сәтті орнатылды!",
        "error": "✘ Қате, мүмкін модуль бұзылған!",
        "overwrite": "✘ Қате, модуль кіріктірілген модульді қайта жазуға тырысты!",
        "dependency": "✘ Тәуелділіктерді орнату қатесі!",
        "unsigned": "✘ Модуль қолтаңбасы расталмады, FHeta-ны жаңартып, қайта көріңіз!",
        "doctheme": "Эмодзилер үшін тақырып.",
        "channel": "Бұл FHeta-дағы барлық жаңартулары бар арна!",
        "install_via_fheta": "Install via FHeta қосу керек пе?",
        "sign_accept": "Қол қою",
        "sign_reject": "Қабылдамау",
        "sign_reason": "Неге қабылдамайсың",
        "sign_note": "Пікір, бос болуы мүмкін",
        "sign_signed": "Сен {name} модуліне қол қойдың.",
        "sign_rejected": "Сен {name} модулін қабылдамадың.",
        "sign_yours": "Пікір",
        "sign_cause": "Себеп",
        "sign_mismatch": "Хеш сервермен сәйкес келмеді, қол қойма және басқа админдерге жаз",
        "sign_failed": "Қол қабылданбады ({error})",
        "sign_decided": "Тексеру жабылып қойған",
        "sign_twice": "Сен дауыс беріп қойдың.",
        "sign_empty": "Себепсіз қабылдамауға болмайды",
        "sign_conflict": "Серверде сенің басқа қолтаңба кілтің бар. Оны FHeta қолданбасында Админ, Команда бөлімінде қалпына келтір, FHeta жаңасын жасайды",
    }

    strings_uz = {
        "_cls_doc": "Modullar va to'plamlarni qidirish moduli! FHeta barcha yangilanishlarini @NFHeta_Updates kanalida kuzatib boring!",
        "lang": "uz",
        "author": "muallif",
        "description": "Tavsif",
        "commands": "Buyruqlar",
        "placeholders": "Pleysholderlar",
        "morecommands": "...va yana {remaining} ta buyruq.",
        "moreplaceholders": "...va yana {remaining} ta pleysholder.",
        "list": "Barcha topilganlar:",
        "search": "{query} so'rovi bo'yicha qidiruv...",
        "noquery": "Siz qidiruv so'rovini kiritmadingiz, misol: {prefix}fheta sizning sorovingiz",
        "notfound": "{query} so'rovi bo'yicha hech narsa topilmadi.",
        "toolong": "Sizning so'rovingiz juda katta, iltimos uni 168 belgigacha qisqartiring.",
        "added": "✔ Reyting qo'shildi!",
        "changed": "✔ Reyting o'zgartirildi!",
        "deleted": "✔ Reyting o'chirildi!",
        "prompt": "Qidirish o'rniga so'rov kiritish.",
        "hint": "Nomi, buyruq, tavsif, muallif.",
        "retry": "Boshqa so'rovni sinab ko'ring.",
        "query": "So'rov",
        "install": "O'rnatish",
        "counter": "{idx}/{total}",
        "app": "Ochish",
        "collection": "To'plam",
        "modules": "Modullar",
        "installedall": "{total} tadan {done} ta modul muvaffaqiyatli o'rnatildi!",
        "success": "✔ Modul muvaffaqiyatli o'rnatildi!",
        "error": "✘ Xatolik, ehtimol modul buzilgan!",
        "overwrite": "✘ Xatolik, modul o'rnatilgan modulni qayta yozishga harakat qildi!",
        "dependency": "✘ Bog'liqliklarni o'rnatish xatosi!",
        "unsigned": "✘ Modul imzosi tasdiqlanmadi, FHeta'ni yangilang va qayta urinib ko'ring!",
        "doctheme": "Emojilar uchun mavзу.",
        "channel": "Bu FHeta-dagi barcha yangilanishlari bo'lgan kanal!",
        "install_via_fheta": "Install via FHeta yoqilsinmi?",
        "sign_accept": "Imzolash",
        "sign_reject": "Rad etish",
        "sign_reason": "Nega rad etyapsan",
        "sign_note": "Izoh, bo'sh bo'lishi mumkin",
        "sign_signed": "{name} ni imzolading.",
        "sign_rejected": "{name} ni rad etding.",
        "sign_yours": "Izoh",
        "sign_cause": "Sabab",
        "sign_mismatch": "Xesh server bilan mos kelmadi, imzolama va boshqa adminlarga yoz",
        "sign_failed": "Imzo qabul qilinmadi ({error})",
        "sign_decided": "Tekshiruv allaqachon yopilgan",
        "sign_twice": "Sen allaqachon ovoz bergansan.",
        "sign_empty": "Sababsiz rad etib bo'lmaydi",
        "sign_conflict": "Serverda senga boshqa imzo kaliti bor. Uni FHeta ilovasida Admin, Jamoa bo'limida tikla va FHeta yangisini yaratadi",
    }

    strings_fr = {
        "_cls_doc": "Module de recherche de modules et de collections! Suivez toutes les actualités FHeta sur @NFHeta_Updates!",
        "lang": "fr",
        "author": "par",
        "description": "Description",
        "commands": "Commandes",
        "placeholders": "Espaces réservés",
        "morecommands": "...et {remaining} commandes supplémentaires.",
        "moreplaceholders": "...et {remaining} espaces réservés supplémentaires.",
        "list": "Tout ce qui a été trouvé:",
        "search": "Recherche pour {query}...",
        "noquery": "Vous n'avez pas entré de requête de recherche, exemple: {prefix}fheta votre requête",
        "notfound": "Rien trouvé for query {query}.",
        "toolong": "Votre requête est too long, please try reducing it to 168 characters.",
        "added": "✔ Note ajoutée!",
        "changed": "✔ Note modifiée!",
        "deleted": "✔ Note supprimée!",
        "prompt": "Entrez une requête pour rechercher.",
        "hint": "Nom, commande, description, auteur.",
        "retry": "Essayez une autre requête.",
        "query": "Requête",
        "install": "Installer",
        "counter": "{idx}/{total}",
        "app": "Ouvrir",
        "collection": "Collection",
        "modules": "Modules",
        "installedall": "{done} sur {total} modules installés avec succès!",
        "success": "✔ Module installé com succès!",
        "error": "✘ Erreur, le module est peut-être cassé!",
        "overwrite": "✘ Erreur, le module a tenté d'écraser le module intégré!",
        "dependency": "✘ Erreur d'installation des dépendances!",
        "unsigned": "✘ Signature du module non confirmée, mettez à jour FHeta et réessayez!",
        "doctheme": "Thème pour les emojis.",
        "channel": "Voici le canal avec toutes les mises à jour dans FHeta!",
        "install_via_fheta": "Activer Install via FHeta ?",
        "sign_accept": "Signer",
        "sign_reject": "Refuser",
        "sign_reason": "Pourquoi tu refuses",
        "sign_note": "Commentaire, peut être vide",
        "sign_signed": "Tu as signé {name}.",
        "sign_rejected": "Tu as refusé {name}.",
        "sign_yours": "Commentaire",
        "sign_cause": "Raison",
        "sign_mismatch": "Le hash ne correspond pas au serveur, ne signe pas et préviens les autres admins",
        "sign_failed": "Signature refusée ({error})",
        "sign_decided": "La vérification est déjà close",
        "sign_twice": "Tu as déjà voté.",
        "sign_empty": "Impossible de refuser sans raison",
        "sign_conflict": "Le serveur a une autre clé de signature pour toi. Réinitialise la dans l'app FHeta, Admin, Équipe et FHeta en créera une nouvelle",
    }

    strings_de = {
        "_cls_doc": "Modul zur Suche nach Modulen und Sammlungen! Verfolgen Sie alle FHeta-Neuigkeiten auf @NFHeta_Updates!",
        "lang": "de",
        "author": "von",
        "description": "Beschreibung",
        "commands": "Befehle",
        "placeholders": "Platzhalter",
        "morecommands": "...und {remaining} weitere Befehle.",
        "moreplaceholders": "...und {remaining} weitere Platzhalter.",
        "list": "Alles Gefundene:",
        "search": "Suche nach {query}...",
        "noquery": "Sie haben keine Suchanfrage eingegeben, Beispiel: {prefix}fheta ihre anfrage",
        "notfound": "Nichts gefunden für Anfrage {query}.",
        "toolong": "Ihre Anfrage ist zu groß, bitte reduzieren Sie sie auf 168 Zeichen.",
        "added": "✔ Bewertung hinzugefügt!",
        "changed": "✔ Bewertung geändert!",
        "deleted": "✔ Bewertung gelöscht!",
        "prompt": "Geben Sie eine Suchanfrage ein.",
        "hint": "Name, Befehl, Beschreibung, Autor.",
        "retry": "Versuchen Sie eine другая запрос.",
        "query": "Anfrage",
        "install": "Installieren",
        "counter": "{idx}/{total}",
        "app": "Öffnen",
        "collection": "Sammlung",
        "modules": "Module",
        "installedall": "{done} von {total} Modulen erfolgreich installiert!",
        "success": "✔ Modul erfolgreich installiert!",
        "error": "✘ Fehler, vielleicht ist das Modul kaputt!",
        "overwrite": "✘ Fehler, Modul hat versucht, das integrierte Modul zu überschreiben!",
        "dependency": "✘ Fehler bei der Installation von Abhängigkeiten!",
        "unsigned": "✘ Modulsignatur nicht bestätigt, aktualisieren Sie FHeta und versuchen Sie es erneut!",
        "doctheme": "Theма für эмодзи.",
        "channel": "Dies ist der Kanal mit allen Updates in FHeta!",
        "install_via_fheta": "Install via FHeta aktivieren?",
        "sign_accept": "Signieren",
        "sign_reject": "Ablehnen",
        "sign_reason": "Warum du ablehnst",
        "sign_note": "Kommentar, darf leer sein",
        "sign_signed": "Du hast {name} signiert.",
        "sign_rejected": "Du hast {name} abgelehnt.",
        "sign_yours": "Kommentar",
        "sign_cause": "Grund",
        "sign_mismatch": "Der Hash stimmt nicht mit dem Server überein, nicht signieren und den anderen Admins melden",
        "sign_failed": "Signatur nicht angenommen ({error})",
        "sign_decided": "Die Prüfung ist schon geschlossen",
        "sign_twice": "Du hast schon abgestimmt.",
        "sign_empty": "Ohne Grund kann man nicht ablehnen",
        "sign_conflict": "Der Server hat einen anderen Signaturschlüssel von dir. Setze ihn in der FHeta App unter Admin, Team zurück und FHeta erstellt einen neuen",
    }

    strings_jp = {
        "_cls_doc": "モジュールとコレクション検索用モジュール！@NFHeta_UpdatesでFHetaのすべてのニュースをフォローしてください！",
        "lang": "jp",
        "author": "作成者",
        "description": "説明",
        "commands": "コマンド",
        "placeholders": "プレースホルダー",
        "morecommands": "...さらに {remaining} 個のコマンド。",
        "moreplaceholders": "...さらに {remaining} 個のプレースホルダー。",
        "list": "見つかったすべて:",
        "search": "{query}を検索中...",
        "noquery": "検索クエリを入力していません、例: {prefix}fheta あなたのクエリ",
        "notfound": "クエリ{query}で何も見つかりませんでした。",
        "toolong": "クエリが大きすぎます。168文字に短縮してください。",
        "added": "✔ 評価が追加されました！",
        "changed": "✔ 評価が変更されました！",
        "deleted": "✔ 評価が削除されました！",
        "prompt": "検索するクエリを入力してください。",
        "hint": "名前、コマンド、説明、作成者。",
        "retry": "別のクエリを試してください。",
        "query": "クエリ",
        "install": "インストール",
        "counter": "{idx}/{total}",
        "app": "開く",
        "collection": "コレクション",
        "modules": "モジュール",
        "installedall": "{total}個中{done}個のモジュールが正常にインストールされました!",
        "success": "✔ モジュールが正常にインストールされました!",
        "error": "✘ エラー, モジュールが壊れている可能性があります!",
        "overwrite": "✘ エラー, モジュールが組み込みモジュールを上書きしようとしました!",
        "dependency": "✘ 依存関係のインストールエラー!",
        "unsigned": "✘ モジュールの署名を確認できません。FHetaを更新してもう一度お試しください!",
        "doctheme": "絵文字のテーマ。",
        "channel": "これはFHetaのすべての更新を含むチャンネルです！",
        "install_via_fheta": "Install via FHetaを有効にしますか？",
        "sign_accept": "署名",
        "sign_reject": "却下",
        "sign_reason": "却下する理由",
        "sign_note": "コメント（空でも可）",
        "sign_signed": "{name} に署名しました。",
        "sign_rejected": "{name} を却下しました。",
        "sign_yours": "コメント",
        "sign_cause": "理由",
        "sign_mismatch": "ハッシュがサーバーと一致しません。署名せず他の管理者に知らせてください",
        "sign_failed": "署名は受理されませんでした（{error}）",
        "sign_decided": "この審査はすでに終了しています",
        "sign_twice": "すでに投票済みです。",
        "sign_empty": "理由なしでは却下できません",
        "sign_conflict": "サーバーに別の署名キーがあります。FHetaアプリの管理、チームでリセットすると、FHetaが新しいキーを作成します",
    }

    THEMES = {
        "default": {
            "search": '<tg-emoji emoji-id="6021451978993834164">🔍</tg-emoji>',
            "error": '<tg-emoji emoji-id="5807692706507399432">❌</tg-emoji>',
            "warn": '<tg-emoji emoji-id="6019102674832595118">⚠️</tg-emoji>',
            "description": '<tg-emoji emoji-id="6030591832608479858">📝</tg-emoji>',
            "command": '<tg-emoji emoji-id="6021582331251268218">⚙️</tg-emoji>',
            "placeholder": '<tg-emoji emoji-id="6021594546138257831">🏷️</tg-emoji>',
            "module": '<tg-emoji emoji-id="6021767126514144698">📦</tg-emoji>',
            "channel": "📢",
            "modules_list": '<tg-emoji emoji-id="6021405408663445899">📋</tg-emoji>',
        },
        "winter": {
            "search": '<tg-emoji emoji-id="5431895003821513760">❄️</tg-emoji>',
            "error": '<tg-emoji emoji-id="5404728536810398694">🧊</tg-emoji>',
            "warn": '<tg-emoji emoji-id="5447644880824181073">🌨️</tg-emoji>',
            "description": '<tg-emoji emoji-id="5255850496291259327">📜</tg-emoji>',
            "command": '<tg-emoji emoji-id="5199503707938505333">🎅</tg-emoji>',
            "placeholder": '<tg-emoji emoji-id="5204046675236109418">🗒️</tg-emoji>',
            "module": '<tg-emoji emoji-id="5197708768091061888">🎁</tg-emoji>',
            "channel": "📢",
            "modules_list": '<tg-emoji emoji-id="5345935030143196497">🎄</tg-emoji>',
        },
        "summer": {
            "search": '<tg-emoji emoji-id="5188217332748527444">🔍</tg-emoji>',
            "error": '<tg-emoji emoji-id="5470049770997292425">🌡️</tg-emoji>',
            "warn": '<tg-emoji emoji-id="5447644880824181073">⚠️</tg-emoji>',
            "description": '<tg-emoji emoji-id="5361684086807076580">🍹</tg-emoji>',
            "command": '<tg-emoji emoji-id="5442644589703866634">🏄</tg-emoji>',
            "placeholder": '<tg-emoji emoji-id="5434121252874756456">🗒️</tg-emoji>',
            "module": '<tg-emoji emoji-id="5433645645376264953">🏖️</tg-emoji>',
            "channel": "📢",
            "modules_list": '<tg-emoji emoji-id="5472178859300363509">🏖️</tg-emoji>',
        },
        "spring": {
            "search": '<tg-emoji emoji-id="5449885771420934013">🌱</tg-emoji>',
            "error": '<tg-emoji emoji-id="5208923808169222461">🥀</tg-emoji>',
            "warn": '<tg-emoji emoji-id="5447644880824181073">⚠️</tg-emoji>',
            "description": '<tg-emoji emoji-id="5251524493561569780">🍃</tg-emoji>',
            "command": '<tg-emoji emoji-id="5449850741667668411">🦋</tg-emoji>',
            "placeholder": '<tg-emoji emoji-id="5434121252874756456">🗒️</tg-emoji>',
            "module": '<tg-emoji emoji-id="5440911110838425969">🌿</tg-emoji>',
            "channel": "📢",
            "modules_list": '<tg-emoji emoji-id="5440748683765227563">🌺</tg-emoji>',
        },
        "autumn": {
            "search": '<tg-emoji emoji-id="5253944419870062295">🍂</tg-emoji>',
            "error": '<tg-emoji emoji-id="5281026503658728615">🍁</tg-emoji>',
            "warn": '<tg-emoji emoji-id="5447644880824181073">⚠️</tg-emoji>',
            "description": '<tg-emoji emoji-id="5406631276042002796">📜</tg-emoji>',
            "command": '<tg-emoji emoji-id="5212963577098417551">🍂</tg-emoji>',
            "placeholder": '<tg-emoji emoji-id="5363965354391388799">🗒️</tg-emoji>',
            "module": '<tg-emoji emoji-id="5249157915041865558">🍄</tg-emoji>',
            "channel": "📢",
            "modules_list": '<tg-emoji emoji-id="5305495722618010655">🍂</tg-emoji>',
        },
    }

    def __init__(self) -> None:
        self.cache: dict[str, dict[str, Any]] = {}
        self.token: str | None = None
        self.userbot = ""
        self.synced_lang: str | None = None
        self.synced_userbot: dict[str, str | None] | None = None
        self.synced_modules: list[dict[str, str | None]] | None = None
        self.inbox_task: asyncio.Task | None = None
        self.sign_task: asyncio.Task | None = None
        self.ballots: dict[str, dict[str, Any]] = {}
        self.signer = FHetaSign()
        self.admin = False
        self.key_ok = False
        self.installing: set[str] = set()
        self.token_lock = asyncio.Lock()
        self.load_lock = asyncio.Lock()
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "install_via_fheta",
                True,
                lambda: self.strings["install_via_fheta"],
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "theme",
                "default",
                lambda: self.strings["doctheme"],
                validator=loader.validators.Choice(["default", "winter", "summer", "spring", "autumn"]),
            ),
        )

    def platform(self) -> str:
        if loader.__name__.startswith("ataraxia."):
            return "ataraxia"
        return "hikka" if loader.__name__.startswith("hikka.") else "heroku"

    def tl(self, client: Any, path: str) -> Any:
        root = next(
            (cls.__module__.split(".")[0] for cls in type(client).__mro__ if cls.__name__ == "TelegramClient"),
            telethon.__name__,
        )
        return importlib.import_module(f"{root}.{path}")

    async def on_unload(self) -> None:
        if self.inbox_task and self.inbox_task is not asyncio.current_task():
            self.inbox_task.cancel()
        if self.sign_task:
            self.sign_task.cancel()
        session = getattr(getattr(self, "api", None), "session", None)
        if session and not session.closed:
            await session.close()
        if hasattr(self.inline, "unregister_bot_update_handler"):
            self.inline.unregister_bot_update_handler("fheta_chosen")
        if getattr(self, "_chosen_client", None) is not None:
            self._chosen_client.remove_event_handler(self.chosen_raw)
        observer = self.chosen_observer()
        if observer is not None:
            observer.handlers[:] = [
                item
                for item in observer.handlers
                if getattr(getattr(item, "handler", None) or getattr(item, "callback", None), "__self__", None)
                is not self
            ]

    def ours(self, result: Any) -> bool:
        return str(getattr(result, "result_id", "")).startswith("fh_")

    def chosen_observer(self) -> Any:
        dispatcher = getattr(self.inline, "_dp", None) if self.platform() == "hikka" else None
        return getattr(dispatcher, "chosen_inline_result_handlers", None) or getattr(
            dispatcher, "chosen_inline_result", None
        )

    @staticmethod
    def save_local(path: Path, source: str) -> None:
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            temporary = Path(folder) / path.name
            temporary.write_bytes(source.encode())
            temporary.replace(path)

    def local_path(self) -> Path:
        if self.platform() == "ataraxia":
            return self.allmodules.source_path(type(self).__name__)
        return loader.LOADED_MODULES_PATH / f"{type(self).__name__}_{self._client.tg_id}.py"

    def detach_url(self, origin: str) -> None:
        if self not in self.allmodules.modules:
            return
        manager = self.lookup("loader")
        installed = dict(manager.get("loaded_modules", {}))
        previous = installed.pop(type(self).__name__, None)
        if previous:
            manager.set("loaded_modules", installed)
        if self.platform() == "heroku":
            urls = manager.get("always_update_modules", [])
            manager.set("always_update_modules", [url for url in urls if url not in (origin, previous)])

    async def persist_install(self) -> None:
        origin = self.__origin__
        if not origin.startswith(("http://", "https://")):
            return
        source = __loader__.get_source(__name__)
        await asyncio.to_thread(self.save_local, self.local_path(), source)
        self.__origin__ = "<file>"
        self.detach_url(origin)
        task = asyncio.current_task()
        if self.platform() == "ataraxia" and task:
            task.add_done_callback(lambda _: self.detach_url(origin))

    async def on_dlmod(self, client: telethon.TelegramClient, _database: loader.Database) -> None:
        await utils.dnd(client, "@FHeta_app", archive=True)

    async def client_ready(self, client: telethon.TelegramClient, _database: loader.Database) -> None:
        await client(self.tl(client, "tl.functions.contacts").UnblockRequest("@FHeta_app"))
        self.userbot = self.get("userbot") or uuid.uuid4().hex
        self.set("userbot", self.userbot)
        self.api = FHetaAPI(self)
        self.ui = FHetaUI(self)
        await self.request_join("NFHeta_Updates", f"{self.ui.emoji('channel')} {self.strings['channel']}")
        if hasattr(self.inline, "register_bot_update_handler"):
            update = self.tl(client, "tl.types").UpdateBotInlineSend

            async def fheta_chosen(event: Any) -> None:
                if isinstance(event, update) and getattr(event, "id", "").startswith("fh_"):
                    await self.chosen(event)

            self.inline.register_bot_update_handler("fheta_chosen", "chosen_inline_result", fheta_chosen)
        else:
            self.watch()
        observer = self.chosen_observer()
        if observer is not None:
            if hasattr(observer, "middleware_key"):
                observer.register(self.chosen, [self.ours], index=0)
            else:
                observer.register(self.chosen, self.ours)
                observer.handlers.insert(0, observer.handlers.pop())
        self.token = self.get("token")
        if not self.token or await self.api.call("GET", "me", retry=False) is None:
            await self.refresh_token()
        await self.persist_install()
        self.inbox_task = asyncio.ensure_future(self.inbox())
        self.sign_task = asyncio.ensure_future(self.signing())

    async def refresh_token(self) -> bool:
        async with self.token_lock:
            try:
                async with self._client.conversation("@FHeta_app") as conversation:
                    await conversation.send_message("/token")
                    value = (await conversation.get_response(timeout=10)).raw_text.strip()
            except Exception:
                return False
            if not value.startswith("fh_"):
                return False
            self.token = value
            self.set("token", value)
            return True

    async def inbox(self) -> None:
        while True:
            lang = self.strings["lang"]
            if (
                self.token
                and lang != self.synced_lang
                and await self.api.call("PUT", "me/lang", json={"lang": lang}) is not None
            ):
                self.synced_lang = lang
            userbot = {"prefix": self.get_prefix(), "bot": getattr(self.inline, "bot_username", None)}
            if (
                self.token
                and userbot != self.synced_userbot
                and await self.api.call("PUT", "me/userbot", json=userbot) is not None
            ):
                self.synced_userbot = userbot
            loaded = self.loaded()
            if (
                self.token
                and loaded != self.synced_modules
                and await self.api.call("PUT", "me/modules", json={"modules": loaded}) is not None
            ):
                self.synced_modules = loaded
            if not self.token:
                await asyncio.sleep(10)
                continue
            accept = self.config["install_via_fheta"]
            items = await self.api.call(
                "POST",
                "me/inbox",
                timeout=35,
                params={
                    "wait": 25 if accept else 0,
                    "platform": self.platform(),
                    "uninstall": "true",
                    "accept": str(accept).lower(),
                },
            )
            if items is None:
                await asyncio.sleep(5)
                continue
            if not accept:
                await asyncio.sleep(10)
                continue
            for item in items:
                if item.get("action") == "uninstall":
                    result, deps = await self.unload(item), []
                else:
                    result, deps = await self.fetch(item["module_id"], item["revision"])
                await self.api.call("PATCH", f"me/installs/{item['id']}", json={"result": result, "deps": deps})
                if self not in self.allmodules.modules:
                    if self.api.session and not self.api.session.closed:
                        await self.api.session.close()
                    return

    def described(self) -> list[tuple[loader.Module, dict[str, str | None]]]:
        found = []
        for mod in self.allmodules.modules:
            origin = str(getattr(mod, "__origin__", "") or "")
            if origin.startswith("<core") or mod is self:
                continue
            name = sha = None
            with contextlib.suppress(Exception):
                name = str(mod.strings["name"])
            with contextlib.suppress(Exception):
                sha = hashlib.sha256(sys.modules[type(mod).__module__].__loader__.get_source(None).encode()).hexdigest()
            found.append((mod, {"name": name or type(mod).__name__, "origin": origin[:2000], "sha256": sha}))
        return found

    def loaded(self) -> list[dict[str, str | None]]:
        return sorted((info for _, info in self.described()), key=lambda item: item["name"] or "")

    def matches(self, info: dict[str, str | None], item: dict[str, Any]) -> bool:
        origin = info["origin"] or ""
        if info["sha256"] == item["revision"] or f"/v1/modules/{item['module_id']}/source" in origin:
            return True
        found = re.match(
            r"https?://(?:raw\.githubusercontent\.com/([^/]+/[^/]+)/|github\.com/([^/]+/[^/]+)/(?:raw|blob)/)(.+)",
            origin.split("?")[0],
        )
        if not found or (found.group(1) or found.group(2)).lower() != item["repo"].lower():
            return False
        rest = unquote(found.group(3))
        return rest == item["path"] or rest.endswith(f"/{item['path']}")

    async def unload(self, item: dict[str, Any]) -> str:
        described = self.described()
        targets = [mod for mod, info in described if self.matches(info, item)] or [
            mod for mod, info in described if (info["name"] or "").lower() == item["name"].lower()
        ]
        if not targets:
            return "error"
        try:
            for mod in targets:
                if self.platform() == "hikka":
                    worked = await self.allmodules.unload_module(type(mod).__name__)
                    keeper = self.lookup("loader")
                    keeper.set(
                        "loaded_modules",
                        {name: link for name, link in keeper.get("loaded_modules", {}).items() if name not in worked},
                    )
                else:
                    await self.lookup("loader").unload_module(type(mod).__name__)
        except Exception:
            return "error"
        return "error" if any(mod in self.allmodules.modules for mod in targets) else "success"

    def watched(self, method: Any, caught: list[Exception]) -> Any:
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await method(*args, **kwargs)
            except Exception as error:
                caught.append(error)
                raise

        return wrapper

    async def load(self, url: str) -> tuple[str, list[str]]:
        async with self.load_lock:
            modules = self.allmodules
            hikka = self.platform() == "hikka"
            caught: list[Exception] = []
            records = logging.handlers.BufferingHandler(100000)
            logging.getLogger().addHandler(records)
            old = {id(mod) for mod in modules.modules}
            if hikka:
                for name in ("register_module", "send_ready_one"):
                    setattr(modules, name, self.watched(getattr(modules, name), caught))
            try:
                status = await asyncio.wait_for(self.lookup("loader").download_and_install(url), 300)
            except TimeoutError:
                status = None
            finally:
                logging.getLogger().removeHandler(records)
                if hikka:
                    for name in ("register_module", "send_ready_one"):
                        delattr(modules, name)
            failed = {type(error).__name__ for error in caught}
            if status == 1 or (
                hikka
                and "SelfSuspend" not in failed
                and any(id(mod) not in old and str(getattr(mod, "__origin__", "")) == url for mod in modules.modules)
            ):
                return "success", []
            logs = "\n".join(logging.Formatter().format(record) for record in records.buffer)
            if "CoreOverwriteError" in failed or "overwrit" in logs.lower():
                return "overwrite", []
            deps = sorted(
                {
                    item.strip(" '\"")
                    for found in re.findall(
                        r"(?:dependency installation \(|missing dependency |installation failed: \[|"
                        r"failed to install: \[|Module needs |install failed \(\[)([^)\]\n]+?)(?:\)|\]|, installing| after)",
                        logs,
                    )
                    for item in found.split(",")
                    if item.strip(" '\"")
                }
            )
            if deps or re.search(r"requirement|dependenc|module needs", logs, re.IGNORECASE):
                return "requirements", deps[:50]
            return "error", []

    async def fetch(self, module_id: str, revision: str | None = None) -> tuple[str, list[str]]:
        status, source = await self.api.send(
            "GET", f"modules/{module_id}/source", params={"revision": revision} if revision else {}, raw=True
        )
        if status != 200 or not isinstance(source, str):
            return "error", []
        sha = hashlib.sha256(source.encode()).hexdigest()
        if revision and sha != revision or not await self.trusted(module_id, sha):
            return "unsigned", []
        return await self.load_source(source, module_id, sha), []

    async def trusted(self, module_id: str, sha: str) -> bool:
        trusted = {
            "GzhspkHH72Sjf6xzteXyw8AsTdXVxitG5vm55_7KkZo",
            "RVg3DTLh-9TSe1wq7ELhdZallFrnwFyc1EGyD7uJ75I",
            "KkcMl6EeaddA4gBIosZ3AIUl80aqlJd7wZ5mIiDbNxI",
            "TkbnI9wj9eBirZ3CBveqkYjwyfsl5lsCLwAR7C6J--g",
            "H_E8wCCxuBTBrmffefaNwSeF_LpzJQxx8qyv2kxr93Q",
            "Cn4nfSzQaQGGSJdzh8_j4rX1u4bTgexn6c7isvwCMHA",
            "px2HE0Vh8RZa9EfOvJ7HTwRYyrfIwF15XXkJU6MtaKk",
            "oERylJK5_5T4ztVvq15Hdu7PlkFTfVXu1lCm2hRYsmk",
        }
        found = await self.api.call("GET", f"modules/{module_id}/signatures", params={"revision": sha})
        if not isinstance(found, dict) or not isinstance(found.get("signatures"), list):
            return False
        signed = set()
        for item in found["signatures"]:
            if not isinstance(item, dict) or not isinstance(item.get("key"), str):
                continue
            key = item["key"]
            if key not in trusted or key in signed or not isinstance(item.get("payload"), str):
                continue
            with contextlib.suppress(ValueError, TypeError):
                data = json.loads(item["payload"])
                if (
                    isinstance(data, dict)
                    and data.get("v") == 1
                    and data.get("module") == module_id
                    and data.get("sha256") == sha
                    and data.get("verdict") == "accept"
                    and self.signer.verify(
                        self.signer.decode(key),
                        b"FHeta-sign-v1\n" + item["payload"].encode(),
                        self.signer.decode(str(item.get("signature"))),
                    )
                ):
                    signed.add(key)
        return len(signed) >= 5

    async def load_source(self, source: str, module_id: str, sha: str) -> str:
        old = {id(mod) for mod in self.allmodules.modules}
        origin = f"fheta://{module_id}/{sha}"
        options = {} if self.platform() == "ataraxia" else {"save_fs": True}
        try:
            done = await self.lookup("loader").load_module(source, None, origin=origin, **options)
        except Exception:
            logging.exception("FHeta could not load %s", module_id)
            done = False
        if done or any(
            id(mod) not in old and str(getattr(mod, "__origin__", "")) == origin for mod in self.allmodules.modules
        ):
            return "success"
        return "error"

    async def signing(self) -> None:
        checked = 0.0
        while True:
            await asyncio.sleep(5)
            if not self.token:
                continue
            if time.monotonic() - checked > 300:
                me = await self.api.call("GET", "me")
                if me is None:
                    continue
                checked = time.monotonic()
                self.admin = bool(me.get("admin"))
                if self.admin:
                    await self.register()
            if not self.admin or not self.key_ok:
                continue
            for review in await self.api.call("GET", "admin/sign/inbox") or []:
                with contextlib.suppress(Exception):
                    await self.present(review)

    async def register(self) -> None:
        for _ in range(2):
            seed = self.get("sign_seed")
            if not seed:
                seed = self.signer.encode(self.signer.create())
                self.set("sign_seed", seed)
            public = self.signer.encode(self.signer.public(self.signer.decode(seed)))
            status, body = await self.api.send("PUT", "admin/key", json={"public_key": public})
            self.key_ok = status == 200
            if status == 409 and (body or {}).get("detail") == "key_taken":
                self.set("sign_seed", None)
                continue
            if status == 409 and (body or {}).get("detail") == "key_exists" and self.get("sign_warned") != public:
                self.set("sign_warned", public)
                await self.inline.bot.send_message(
                    self.tg_id, f"{self.ui.emoji('warn')} <b>{self.strings['sign_conflict']}</b>", parse_mode="HTML"
                )
            return

    def href(self, url: str, label: str) -> str:
        return f'<a href="{utils.escape_html(url)}">{label}</a>'

    def person(self, value: dict[str, Any] | None) -> str:
        if not value:
            return "???"
        label = value.get("name") or (f"@{value['username']}" if value.get("username") else str(value["id"]))
        return self.href(f"https://t.me/FHeta_app?startapp=admin_user_{int(value['id'])}", utils.escape_html(label))

    def card(self, review: dict[str, Any], sha: str) -> str:
        escape = utils.escape_html
        developer = review.get("developer") or {}
        handle = (developer.get("username") or "").lower()
        authors = [
            self.href(f"https://t.me/{part.strip().lstrip('@')}", escape(part.strip()))
            if part.strip().startswith("@")
            else escape(part.strip())
            for part in (review.get("author") or "").split(",")
            if part.strip() and part.strip().lstrip("@").lower() != handle
        ]
        if developer:
            authors.append(self.person(developer))
        version = ""
        if review.get("version") and review.get("previous") and review["previous"] != review["version"]:
            version = f" (<code>v{escape(review['previous'])}</code> → <code>v{escape(review['version'])}</code>)"
        elif review.get("version"):
            version = f" (<code>v{escape(review['version'])}</code>)"
        text = (
            f"{self.ui.emoji('module')} <b>{self.heading(review)}</b> <b>{self.strings['author']}</b> "
            f"<b>{', '.join(authors) or '???'}</b>{version}"
        )
        description = self.ui.text(review.get("description"))
        if description:
            text += (
                f"\n\n{self.ui.emoji('description')} <b>{self.strings['description']}</b>\n"
                f"<blockquote expandable>{escape(description)}</blockquote>"
            )
        text += (
            f"\n\n{self.ui.emoji('placeholder')} <b>SHA-256</b>\n<blockquote expandable><code>{sha}</code></blockquote>"
        )
        return text

    def heading(self, review: dict[str, Any]) -> str:
        return self.href(
            review.get("url") or f"https://t.me/FHeta_app?startapp=module_{review['module_id']}",
            utils.escape_html(review.get("name") or review["path"]),
        )

    def styled(self, buttons: list[list[dict[str, Any]]]) -> dict[str, Any] | None:
        try:
            ready = self.inline.generate_markup(
                [
                    [
                        {"text": button["text"], "data": "fheta"}
                        if "switch" in button
                        else {key: value for key, value in button.items() if key not in ("icon", "style")}
                        for button in row
                    ]
                    for row in buttons
                ]
            )
            built = ready.to_python() if hasattr(ready, "to_python") else ready.model_dump(exclude_none=True)
        except Exception:
            return None
        for row, line in zip(buttons, built["inline_keyboard"], strict=False):
            for button, item in zip(row, line, strict=False):
                if "icon" in button:
                    item["icon_custom_emoji_id"] = button["icon"]
                if "style" in button:
                    item["style"] = button["style"]
                if "switch" in button:
                    item.pop("callback_data", None)
                    item["switch_inline_query_current_chat"] = button["switch"]
        return built

    async def bot_api(self, method: str, body: dict[str, Any]) -> Any:
        token = getattr(self.inline, "_token", None) or getattr(self.inline.bot, "token", None)
        if not token:
            return None
        session = await self.api.connect()
        with contextlib.suppress(asyncio.TimeoutError, aiohttp.ClientError, ValueError):
            async with session.post(
                f"https://api.telegram.org/bot{token}/{method}", json=body, timeout=aiohttp.ClientTimeout(total=15)
            ) as response:
                data = await response.json(content_type=None)
                return data.get("result") if data.get("ok") else None
        return None

    async def post(self, state: dict[str, Any], text: str, buttons: list[list[dict[str, Any]]]) -> None:
        markup = self.styled(buttons)
        banner = state["review"].get("banner")
        body = {
            "text": text,
            "parse_mode": "HTML",
            "reply_markup": markup or {"inline_keyboard": []},
            "link_preview_options": {"url": banner, "show_above_text": True, "prefer_large_media": True}
            if banner
            else {"is_disabled": True},
        }
        if state.get("sent"):
            await self.bot_api("editMessageText", {**state["sent"], **body})
            return
        sent = await self.bot_api("sendMessage", {"chat_id": self.tg_id, **body}) if markup else None
        if sent:
            state["sent"] = {"chat_id": sent["chat"]["id"], "message_id": sent["message_id"]}
            return
        state["form"] = await self.inline.form(
            text,
            self.inline.bot_id,
            reply_markup=self.bare(buttons),
            force_me=True,
        )

    def bare(self, buttons: list[list[dict[str, Any]]]) -> list[list[dict[str, Any]]]:
        return [
            [
                {"text": button["text"], "switch_inline_query_current_chat": button["switch"]}
                if "switch" in button
                else {key: value for key, value in button.items() if key not in ("icon", "style")}
                for button in row
            ]
            for row in buttons
        ]

    def app_button(self, review: dict[str, Any]) -> dict[str, Any]:
        return {
            "text": self.strings["app"],
            "icon": "6024106569430472546",
            "url": f"https://t.me/FHeta_app?startapp=admin_review_{review['id']}",
        }

    async def present(self, review: dict[str, Any]) -> None:
        status, source = await self.api.send("GET", f"admin/reviews/{review['id']}/source", raw=True, timeout=30)
        if status != 200 or not isinstance(source, str):
            return
        sha = hashlib.sha256(source.encode()).hexdigest()
        state = {"review": review, "sha": sha}
        text = self.card(review, sha)
        if sha != review["sha256"]:
            await self.post(
                state,
                f"{text}\n\n{self.ui.emoji('warn')} <b>{self.strings['sign_mismatch']}</b>",
                [[self.app_button(review)]],
            )
            return
        key = uuid.uuid4().hex[:12]
        while len(self.ballots) >= 50:
            self.ballots.pop(next(iter(self.ballots)))
        self.ballots[key] = state
        await self.post(
            state,
            text,
            [
                [
                    {
                        "text": self.strings["sign_accept"],
                        "icon": "6019175208240289774",
                        "style": "success",
                        "switch": f"fheta sign {key} ",
                    },
                    {
                        "text": self.strings["sign_reject"],
                        "icon": "5807692706507399432",
                        "style": "danger",
                        "switch": f"fheta reject {key} ",
                    },
                ],
                [self.app_button(review)],
            ],
        )

    def caller(self, event: Any) -> int | None:
        for item in (event, getattr(event, "inline_query", None), getattr(event, "query", None)):
            user = getattr(item, "from_user", None)
            if user is not None:
                return getattr(user, "id", None)
            if isinstance(getattr(item, "user_id", None), int):
                return item.user_id
        return None

    async def ballot(self, event: Any, query: str) -> Any:
        parts = query.split(maxsplit=2)
        if len(parts) < 2 or parts[0] not in ("sign", "reject") or parts[1] not in self.ballots:
            return None
        if self.caller(event) not in (None, self.tg_id):
            return None
        reason = parts[2].strip()[:500] if len(parts) == 3 else ""
        if parts[0] == "reject" and not reason:
            return await self.stub(
                event,
                {
                    "title": self.strings["sign_reason"],
                    "description": self.strings["sign_empty"],
                    "message": f"{self.ui.emoji('warn')} <b>{self.strings['sign_empty']}</b>",
                    "thumb": "https://raw.githubusercontent.com/Fixyres/FModules/refs/heads/main/assets/FHeta/try_other_query.png",
                },
            )
        key = self.remember(
            {"ballot": parts[1], "verdict": "accept" if parts[0] == "sign" else "reject", "reason": reason}
        )
        title = self.strings["sign_accept" if parts[0] == "sign" else "sign_reject"]
        description = reason or self.strings["sign_note"]
        if hasattr(event, "builder"):
            await event.answer(
                [
                    await event.builder.article(
                        id=f"fh_{key}_0",
                        title=utils.escape_html(title),
                        description=utils.escape_html(description),
                        text="🪐",
                    )
                ],
                cache_time=0,
            )
            return None
        self.watch()
        await event.answer(
            [
                {
                    "type": "article",
                    "id": f"fh_{key}_0",
                    "title": title,
                    "description": description,
                    "input_message_content": {"message_text": "🪐", "parse_mode": "HTML"},
                    "reply_markup": {"inline_keyboard": [[{"text": "🪐", "callback_data": "fheta"}]]},
                }
            ],
            cache_time=0,
        )
        return None

    async def cast(self, event: Any, saved: dict[str, Any]) -> None:
        if self.caller(event) not in (None, self.tg_id):
            return
        state = self.ballots.get(saved["ballot"])
        if not state:
            return
        text, done = await self.vote(state, saved["verdict"], saved["reason"] or None)
        await self.put(event, text, self.bare([[self.app_button(state["review"])]]), state["review"].get("banner"))
        if not done:
            return
        self.ballots.pop(saved["ballot"], None)
        if state.get("sent"):
            await self.bot_api("deleteMessage", state["sent"])
        elif state.get("form"):
            with contextlib.suppress(Exception):
                await state["form"].delete()

    async def vote(self, state: dict[str, Any], verdict: str, reason: str | None) -> tuple[str, bool]:
        review = state["review"]
        payload = json.dumps(
            {
                "v": 1,
                "review": review["id"],
                "module": review["module_id"],
                "sha256": state["sha"],
                "verdict": verdict,
                "at": int(time.time()),
            },
            separators=(",", ":"),
        )
        signature = self.signer.encode(
            self.signer.sign(self.signer.decode(self.get("sign_seed") or ""), b"FHeta-sign-v1\n" + payload.encode())
        )
        status, body = await self.api.send(
            "POST",
            f"admin/reviews/{review['id']}/signatures",
            json={"payload": payload, "signature": signature, "reason": reason},
        )
        if status != 200 or not isinstance(body, dict):
            error = str((body or {}).get("detail") if isinstance(body, dict) else status)
            text = {
                "already_decided": self.strings["sign_decided"],
                "already_signed": self.strings["sign_twice"],
                "reason_required": self.strings["sign_empty"],
            }.get(error) or self.strings["sign_failed"].format(error=utils.escape_html(error))
            return f"{self.ui.emoji('error')} <b>{text}</b>", error == "already_signed"
        icon = (
            '<tg-emoji emoji-id="6019175208240289774">✅</tg-emoji>'
            if verdict == "accept"
            else '<tg-emoji emoji-id="5807692706507399432">❌</tg-emoji>'
        )
        text = f"{icon} <b>{self.strings['sign_signed' if verdict == 'accept' else 'sign_rejected'].format(name=self.heading(review))}</b>"
        if reason:
            text += f"\n\n{self.ui.emoji('description')} <b>{self.strings['sign_yours' if verdict == 'accept' else 'sign_cause']}:</b> <code>{utils.escape_html(reason)}</code>"
        return text, True

    async def put(self, event: Any, text: str, buttons: list[list[dict[str, Any]]], banner: str | None) -> None:
        if self.platform() == "hikka":
            await self.edit(event, text, buttons, banner)
            return
        markup = self.inline.generate_markup(buttons)
        if not hasattr(self.inline.bot, "edit_message"):
            await self.inline.bot.edit_message_text(
                text,
                inline_message_id=base64.urlsafe_b64encode(bytes(event.msg_id)[4:]).decode().rstrip("="),
                parse_mode="HTML",
                reply_markup=markup,
                link_preview_options={"url": banner, "show_above_text": True} if banner else {"is_disabled": True},
            )
            return
        await self.inline.bot.edit_message(
            event.msg_id,
            None,
            text,
            parse_mode="HTML",
            buttons=markup,
            link_preview=banner is not None,
            invert_media=banner is not None,
        )

    async def answer(self, callback: Any, text: str | None = None, alert: bool = False) -> None:
        if hasattr(callback, "answer"):
            await callback.answer(text=text or "", show_alert=alert)

    def banner(self, text: str, data: dict[str, Any]) -> str:
        banner = data.get("banner")
        return f'<a href="{banner}">&#8204;</a>' + text if banner and banner not in text else text

    def markup(self, buttons: list[list[dict[str, Any]]]) -> Any:
        if self.platform() != "hikka":
            return self.inline.generate_markup(buttons)
        ready = self.inline.generate_markup(self.plain(buttons))
        built = ready.to_python() if hasattr(ready, "to_python") else ready.model_dump(exclude_none=True)
        for row_index, row in enumerate(buttons):
            for index, button in enumerate(row):
                if "copy" in button:
                    built["inline_keyboard"][row_index][index] = {
                        "text": button["text"],
                        "copy_text": {"text": button["copy"]},
                    }
        return built

    def plain(self, buttons: list[list[dict[str, Any]]]) -> list[list[dict[str, Any]]]:
        return [
            [{"text": button["text"], "data": "fheta"} if "copy" in button else button for button in row]
            for row in buttons
        ]

    def client_html(self, text: str) -> str:
        if self.platform() != "hikka":
            return text
        return re.sub(r'<tg-emoji emoji-id="(\d+)">(.*?)</tg-emoji>', r"<emoji document_id=\1>\2</emoji>", text)

    def remember(self, entry: dict[str, Any]) -> str:
        key = uuid.uuid4().hex[:8]
        while len(self.cache) >= 100:
            self.cache.pop(next(iter(self.cache)))
        self.cache[key] = entry
        return key

    async def stub(self, event: Any, result: dict[str, str]) -> dict[str, str] | None:
        if self.platform() != "hikka":
            return result
        await event.answer(
            [
                {
                    "type": "article",
                    "id": f"fh_{self.remember({'text': result['message']})}_0",
                    "title": result["title"],
                    "description": result["description"],
                    "thumbnail_url": result["thumb"],
                    "input_message_content": {"message_text": result["message"], "parse_mode": "HTML"},
                    "reply_markup": {"inline_keyboard": [[{"text": "🪐", "callback_data": "fheta"}]]},
                }
            ],
            cache_time=0,
        )
        return None

    async def edit(
        self, target: Any, text: str, buttons: list[list[dict[str, Any]]], banner: str | None = None
    ) -> None:
        if self.platform() == "hikka":
            inline_id = getattr(target, "inline_message_id", None)
            message = getattr(target, "message", None)
            session = await self.api.connect()
            with contextlib.suppress(asyncio.TimeoutError, aiohttp.ClientError):
                async with session.post(
                    f"https://api.telegram.org/bot{getattr(self.inline, '_token', None) or self.inline.bot.token}/editMessageText",
                    json={
                        **(
                            {"inline_message_id": inline_id}
                            if inline_id
                            else {"chat_id": message.chat.id, "message_id": message.message_id}
                        ),
                        "text": text,
                        "parse_mode": "HTML",
                        "reply_markup": self.markup(buttons) if buttons else {"inline_keyboard": []},
                        "link_preview_options": {"url": banner, "show_above_text": True}
                        if banner
                        else {"is_disabled": True},
                    },
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as response:
                    await response.read()
            return
        if not hasattr(self.inline.bot, "edit_message"):
            await target.edit(
                text,
                reply_markup=buttons,
                link_preview_options={"url": banner, "show_above_text": True} if banner else {"is_disabled": True},
            )
            return
        inline_id = getattr(target, "inline_message_id", None)
        await self.inline.bot.edit_message(
            inline_id or target.chat_id,
            None if inline_id else target.message_id,
            text,
            parse_mode="HTML",
            buttons=self.inline.generate_markup(buttons),
            link_preview=banner is not None,
            invert_media=banner is not None,
        )

    async def chosen(self, event: Any) -> None:
        parts = str(getattr(event, "result_id", None) or getattr(event, "id", "")).split("_")
        if len(parts) != 3 or parts[1] not in self.cache:
            return
        saved, index = self.cache[parts[1]], int(parts[2])
        if "ballot" in saved:
            return await self.cast(event, saved)
        if "text" in saved:
            return await self.edit(event, saved["text"], [])
        if index >= len(saved["mods"]):
            return
        data = saved["mods"][index]
        await self.put(
            event,
            self.banner(self.ui.format(data), data),
            self.ui.buttons(0, [data], saved["query"]),
            data.get("banner"),
        )

    def watch(self) -> None:
        client = getattr(self.inline, "_bot_client", None)
        if client is None or client is getattr(self, "_chosen_client", None):
            return
        if getattr(self, "_chosen_client", None) is not None:
            self._chosen_client.remove_event_handler(self.chosen_raw)
        client.add_event_handler(
            self.chosen_raw,
            self.tl(client, "events").Raw(types=self.tl(client, "tl.types").UpdateBotInlineSend),
        )
        self._chosen_client = client

    async def chosen_raw(self, event: Any) -> None:
        if str(getattr(event, "id", "")).startswith("fh_") and getattr(event, "msg_id", None) is not None:
            await self.chosen(event)

    async def show(self, callback: Any, index: int, modules: list[dict[str, Any]], query: str) -> None:
        await self.answer(callback)
        await self.edit(
            callback,
            f"{self.ui.emoji('modules_list')} <b>{self.strings['list']}</b>",
            self.ui.pagination(modules, query, index // 8, index),
        )

    async def page(self, callback: Any, page: int, modules: list[dict[str, Any]], query: str, current: int) -> None:
        await self.answer(callback)
        await self.edit(
            callback,
            f"{self.ui.emoji('modules_list')} <b>{self.strings['list']}</b>",
            self.ui.pagination(modules, query, page, current),
        )

    async def navigate(self, callback: Any, index: int, modules: list[dict[str, Any]], query: str) -> None:
        await self.answer(callback)
        if 0 <= index < len(modules):
            data = modules[index]
            await self.edit(
                callback,
                self.banner(self.ui.format(data), data),
                self.ui.buttons(index, modules, query),
                data.get("banner"),
            )

    async def rate(self, callback: Any, action: str, index: int, modules: list[dict[str, Any]], query: str) -> None:
        data = modules[index]
        collection = data.get("kind") == "collection"
        path = f"{'collections' if collection else 'modules'}/{data['id']}"
        current = await self.api.call("GET", path if collection else f"{path}/rating")
        if current is None:
            return await self.answer(callback, self.strings["error"], True)
        if current.get("my_vote") == action:
            stats, key = await self.api.call("DELETE", f"{path}/rating"), "deleted"
        else:
            stats = await self.api.call("PUT", f"{path}/rating", json={"vote": action})
            key = "changed" if current.get("my_vote") else "added"
        if stats is None:
            return await self.answer(callback, self.strings["error"], True)
        data.update(likes=stats["likes"], dislikes=stats["dislikes"])
        await self.edit(
            callback,
            self.banner(self.ui.format(data), data),
            self.ui.buttons(index, modules, query),
            data.get("banner"),
        )
        await self.answer(callback, self.strings[key], True)

    async def install(self, callback: Any, index: int, modules: list[dict[str, Any]], query: str) -> None:
        data = modules[index]
        if data.get("kind") != "collection":
            result, _ = await self.fetch(data["id"])
            if result == "success":
                await self.api.call("POST", "me/installs", json={"module_id": data["id"], "done": True})
            return await self.answer(callback, self.strings[{"requirements": "dependency"}.get(result, result)], True)
        if data["id"] in self.installing:
            return await self.answer(callback)
        self.installing.add(data["id"])
        items = data.get("modules") or []
        done = 0
        try:
            for item in items:
                if (await self.fetch(item["id"]))[0] == "success":
                    done += 1
                    await self.api.call("POST", "me/installs", json={"module_id": item["id"], "done": True})
        finally:
            self.installing.discard(data["id"])
        await self.answer(
            callback,
            f"{'✔' if done == len(items) else '✘'} " + self.strings["installedall"].format(done=done, total=len(items)),
            True,
        )

    async def search(self, query: str) -> list[dict[str, Any]] | None:
        found = await self.api.call(
            "GET",
            "search",
            params={
                "query": query,
                "userbot": self.platform(),
            },
        )
        if not found:
            return None
        items = [
            {**item, "kind": "collection", "banner": item.get("avatar")} for item in found.get("collections", [])
        ] + found.get("results", [])
        return items or None

    @loader.inline_handler(
        ru_doc="(запрос) - поиск модулей и коллекций.",
        ua_doc="(запит) - пошук модулів і колекцій.",
        kz_doc="(сұрау) - модульдер мен жинақтарды іздеу.",
        uz_doc="(so'rov) - modullar va to'plamlarni qidirish.",
        fr_doc="(requête) - rechercher des modules et des collections.",
        de_doc="(anfrage) - module und sammlungen suchen.",
        jp_doc="(クエリ) - モジュールとコレクションを検索します。",
    )
    async def fheta(self, event: loader.InlineCall) -> dict[str, str] | None:
        """(query) - search modules and collections."""
        query = event.args
        if query.startswith(("sign ", "reject ")) and self.ballots:
            return await self.ballot(event, query)
        if not query:
            return await self.stub(
                event,
                {
                    "title": self.strings["prompt"],
                    "description": self.strings["hint"],
                    "message": f"{self.ui.emoji('error')} <b>{self.strings['noquery'].format(prefix=f'<code>@{self.inline.bot_username} ')}</code></b>",
                    "thumb": "https://raw.githubusercontent.com/Fixyres/FModules/refs/heads/main/assets/FHeta/magnifying_glass.png",
                },
            )
        if len(query) > 168:
            return await self.stub(
                event,
                {
                    "title": self.strings["toolong"],
                    "description": self.strings["retry"],
                    "message": f"{self.ui.emoji('warn')} <b>{self.strings['toolong']}</b>",
                    "thumb": "https://raw.githubusercontent.com/Fixyres/FModules/refs/heads/main/assets/FHeta/try_other_query.png",
                },
            )
        modules = await self.search(query)
        if not modules:
            return await self.stub(
                event,
                {
                    "title": self.strings["retry"],
                    "description": self.strings["hint"],
                    "message": f"{self.ui.emoji('error')} <b>{self.strings['notfound'].format(query=f'<code>{utils.escape_html(query)}</code>')}</b>",
                    "thumb": "https://raw.githubusercontent.com/Fixyres/FModules/refs/heads/main/assets/FHeta/try_other_query.png",
                },
            )
        key = self.remember({"query": query, "mods": modules[:50]})
        results = []
        for index, data in enumerate(modules[:50]):
            description = self.ui.text(data.get("description"))
            description = description[:250] + ("..." if len(description) > 250 else "")
            thumb = (
                data.get("icon")
                or data.get("avatar")
                or "https://raw.githubusercontent.com/Fixyres/FModules/refs/heads/main/assets/FHeta/empty_pic.png"
            )
            name = data.get("name") or ""
            if not hasattr(event, "builder"):
                self.watch()
                results.append(
                    {
                        "type": "article",
                        "id": f"fh_{key}_{index}",
                        "title": name,
                        "description": description,
                        "thumbnail_url": thumb,
                        "input_message_content": {"message_text": "🪐", "parse_mode": "HTML"},
                        "reply_markup": self.markup(self.ui.buttons(0, [data], query)),
                    }
                )
                continue
            results.append(
                await event.builder.article(
                    id=f"fh_{key}_{index}",
                    title=utils.escape_html(name),
                    description=utils.escape_html(description),
                    thumb=self.inline._web_document(thumb),
                    text="🪐",
                    parse_mode="HTML",
                    buttons=self.inline.generate_markup(self.ui.buttons(0, [data], query)),
                )
            )
        await event.answer(results, cache_time=0)

    @loader.command(
        ru_doc="(запрос) - поиск модулей и коллекций.",
        ua_doc="(запит) - пошук модулів і колекцій.",
        kz_doc="(сұрау) - модульдер мен жинақтарды іздеу.",
        uz_doc="(so'rov) - modullar va to'plamlarni qidirish.",
        fr_doc="(requête) - rechercher des modules et des collections.",
        de_doc="(anfrage) - module und sammlungen suchen.",
        jp_doc="(クエリ) - モジュールとコレクションを検索します。",
    )
    async def fhetacmd(self, message: telethon.types.Message) -> Any:
        """(query) - search modules and collections."""
        query = utils.get_args_raw(message)
        if not query:
            return await utils.answer(
                message,
                self.client_html(
                    f"{self.ui.emoji('error')} <b>{self.strings['noquery'].format(prefix=f'<code>{self.get_prefix()}')}</code></b>"
                ),
            )
        if len(query) > 168:
            return await utils.answer(
                message, self.client_html(f"{self.ui.emoji('warn')} <b>{self.strings['toolong']}</b>")
            )
        message = await utils.answer(
            message,
            self.client_html(
                f"{self.ui.emoji('search')} <b>{self.strings['search'].format(query=f'<code>{utils.escape_html(query)}</code>')}</b>"
            ),
        )
        modules = await self.search(query)
        if not modules:
            return await utils.answer(
                message,
                self.client_html(
                    f"{self.ui.emoji('error')} <b>{self.strings['notfound'].format(query=f'<code>{utils.escape_html(query)}</code>')}</b>"
                ),
            )
        data = modules[0]
        buttons = self.ui.buttons(0, modules, query)
        text = self.banner(self.ui.format(data), data)
        form = await self.inline.form(
            text,
            message,
            reply_markup=self.plain(buttons) if self.platform() == "hikka" else buttons,
            silent=True,
        )
        if form and (data.get("banner") or self.platform() == "hikka"):
            await asyncio.sleep(0.4)
            await self.edit(form, text, buttons, data.get("banner"))
