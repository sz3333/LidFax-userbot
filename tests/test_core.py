"""Offline regression checks. Run with python -m unittest discover -s tests."""

import builtins
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import hikka

# Import the real helpers without initializing the client, CLI or Telegram libraries.
stubs = {
    name: MagicMock()
    for name in (
        "requests", "git", "grapheme", "emoji", "aiogram.types", "lidfaxtl",
        "lidfaxtl.hints", "lidfaxtl.extensions.html", "lidfaxtl.tl.types", "lidfaxtl.tl.custom.message",
        "lidfaxtl.tl.functions.account", "lidfaxtl.tl.functions.channels",
        "lidfaxtl.tl.functions.messages", "lidfaxtl.errors.rpcerrorlist",
        "hikka.main", "hikka.tl_cache", "hikka.inline.types", "hikka.version",
        "hikka._reference_finder", "hikka.translations", "lidfaxtl.tl.tlobject",
        "hikka.security", "hikka.inline.core", "lidfaxtl.errors",
    )
}
stubs["hikka.main"].__name__ = "hikka.main"
stubs["hikka.translations"].SUPPORTED_LANGUAGES = ["en"]
stubs["hikka.translations"].translator.getdict.side_effect = (
    lambda key, **kwargs: {"en": key}
)
with patch.dict(sys.modules, stubs), patch.dict(vars(hikka)):
    from hikka import utils, validators
    from hikka.database import Database
    from hikka.types import ConfigValue, ModuleConfig

    # The loader normally installs an import hook and creates a modules directory.
    with patch.object(builtins, "__import__", builtins.__import__), patch.object(
        Path, "mkdir"
    ):
        from hikka.loader import Modules
        from hikka.dispatcher import CommandDispatcher
        from hikka.modules.settings import CoreMod
        from hikka.modules.lidfax_config import LidFaxConfigMod


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Database(SimpleNamespace(tg_id=1))
        self.db._db_file = Path(tmp.name) / "config-1.json"

    def test_bad_database_is_not_treated_as_a_new_one(self):
        for data in ("{", "[]"):
            self.db._db_file.write_text(data)
            with self.assertRaises(RuntimeError):
                self.db.read()
            self.assertEqual(self.db._db_file.read_text(), data)

    def test_recent_revision_survives_nested_mutation(self):
        for n in range(18):
            self.db._next_revision_call = 0
            self.db.set("m", "data", [n])
        self.db["m"]["data"].append(object())
        with self.assertRaisesRegex(RuntimeError, "last revision"):
            self.db.save()
        self.assertEqual(self.db["m"]["data"], [17])

    def test_revisions_discard_oldest(self):
        for n in range(18):
            self.db._next_revision_call = 0
            self.db.set("m", "v", n)
        self.assertEqual([r["m"]["v"] for r in self.db._revisions], list(range(3, 18)))

    def test_invalid_keys_are_removed_without_mutating_iterator(self):
        data = {None: {}, "m": {None: 1, 1.5: 2, "ok": 3}}
        with self.assertLogs("hikka.database", level="WARNING"):
            self.assertTrue(self.db.process_db_autofix(data))
        self.assertEqual(data, {"m": {"ok": 3}})
        self.assertFalse(self.db.process_db_autofix([]))

    def test_failed_replace_preserves_previous_file(self):
        self.assertTrue(self.db.set("m", "value", 1))
        with patch("os.replace", side_effect=OSError("disk full")):
            with self.assertLogs("hikka.database", level="ERROR"):
                self.assertFalse(self.db.set("m", "value", 2))
        self.assertEqual(json.loads(self.db._db_file.read_text()), {"m": {"value": 1}})
        self.assertEqual(list(self.db._db_file.parent.iterdir()), [self.db._db_file])

    def test_pointer_mutations_survive_reload(self):
        numbers = self.db.pointer("m", "numbers", [])
        numbers.extend([3, 1, 2])
        numbers.sort()
        numbers.reverse()
        options = self.db.pointer("m", "options", {})
        options.update(first=1)
        if sys.version_info >= (3, 9):
            options |= {"second": 2}
        self.db.clear()
        self.db.read()
        self.assertEqual(self.db["m"]["numbers"], [3, 2, 1])
        self.assertEqual(self.db["m"]["options"], dict(options))
        self.assertEqual(self.db.pointer("m", "numbers"), numbers)
        self.assertEqual(self.db.pointer("m", "other", 0), 0)

    def test_data_replacement_is_a_single_save(self):
        for initial in ([1], {"x": 1}):
            pointer = self.db.pointer("m", str(type(initial)), initial)
            with patch.object(self.db, "set") as save:
                pointer.data = pointer
                save.assert_called_once_with("m", str(type(initial)), initial)


class RedisTests(unittest.IsolatedAsyncioTestCase):
    async def test_changes_during_write_are_flushed(self):
        db = Database(SimpleNamespace(tg_id=1))
        db._redis = MagicMock()
        writes = []

        async def write():
            writes.append(db["m"]["v"])
            if len(writes) == 1:
                db.set("m", "v", 2)

        with patch("asyncio.sleep", new_callable=AsyncMock), patch.object(
            db, "remote_force_save", write
        ):
            db.set("m", "v", 1)
            await db._saving_task
        self.assertEqual(writes, [1, 2])
        self.assertIsNone(db._saving_task)

    async def test_redis_recovers_after_failed_save(self):
        db = Database(SimpleNamespace(tg_id=1))
        db._redis = MagicMock()
        pipe = db._redis.pipeline.return_value.__enter__.return_value
        pipe.execute.side_effect = [OSError, None]
        with patch("asyncio.sleep", new_callable=AsyncMock):
            with self.assertLogs("hikka.database", level="ERROR"):
                db.set("m", "v", 1)
                self.assertFalse(await db._saving_task)
            db.set("m", "v", 2)
            self.assertTrue(await db._saving_task)
        self.assertEqual(json.loads(pipe.set.call_args.args[1]), {"m": {"v": 2}})


class ConfigTests(unittest.TestCase):
    def test_series_keeps_zero_and_false(self):
        self.assertEqual(validators.Series(validators.Integer()).validate("0, 1"), [0, 1])
        self.assertEqual(validators.Series(validators.Boolean()).validate("no, yes"), [False, True])
        with self.assertRaises(validators.ValidationError):
            validators.Series(min_len=2).validate("value,  ")

    def test_entity_names_and_ids(self):
        entity = validators.EntityLike()
        self.assertEqual(entity.validate("https://t.me/Example"), "@Example")
        self.assertEqual(entity.validate("@Example"), "@Example")
        self.assertEqual(entity.validate(12345), 12345)
        self.assertEqual(entity.validate("-10012345"), 12345)
        with self.assertRaises(validators.ValidationError):
            entity.validate("two words")

    def test_selection_order_and_empty_values(self):
        choices = validators.MultiChoice([1, 2, 3])
        self.assertEqual(choices.validate([3, 1, 3, 2]), [3, 1, 2])
        empty = validators.NoneType()
        self.assertIsNone(empty.validate(None))
        with self.assertRaises(validators.ValidationError):
            empty.validate("text")
        with self.assertRaises(validators.ValidationError):
            validators.TelegramID().validate("-100")

    @patch.object(hikka, "validators", validators, create=True)
    def test_config_dictionary_matches_validated_values(self):
        config = ModuleConfig(ConfigValue("n", 5, validator=validators.Integer()))
        config["n"] = "12"
        self.assertEqual(config.get("n"), 12)
        config.set_no_raise("n", "invalid")
        self.assertEqual(dict(config), {"n": 5})
        self.assertEqual(config["n"], 5)


class ArgumentTests(unittest.TestCase):
    def test_empty_message_and_unclosed_quotes(self):
        empty = SimpleNamespace(message=None)
        self.assertEqual(utils.get_args(empty), [])
        self.assertEqual(utils.get_args_raw(empty), "")
        self.assertEqual(utils.get_args_split_by(empty, ","), [])
        self.assertEqual(utils.get_args('.x "unfinished text'), ['"unfinished text'])
        self.assertEqual(utils.get_args('.x "a b" c'), ["a b", "c"])

    def test_html_args_keep_emoji_offsets(self):
        entity = SimpleNamespace(offset=6, length=2)
        message = SimpleNamespace(text="🚀go\n 😎", client=Mock())
        message.client.loader.get_prefix.return_value = "🚀"
        with patch.object(utils, "parser") as parser:
            parser.parse.return_value = (message.text, [entity])
            utils.get_args_html(message)
            parser.unparse.assert_called_once_with("😎", [entity])
        self.assertEqual((entity.offset, entity.length), (0, 2))

    def test_split_offsets_include_skipped_whitespace(self):
        with patch.object(utils, "parser") as parser, patch.object(utils, "grapheme") as grapheme:
            parser.unparse.side_effect = lambda text, entities: text
            grapheme.safe_split_index.side_effect = lambda text, index: index
            parts = list(utils.smart_split("ab xyz😎", [], length=4))
        self.assertEqual(parts, ["ab", "xyz", "😎"])


class CommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.modules = Modules.__new__(Modules)
        self.modules._core_commands = []
        self.modules.aliases = {}
        self.modules.commands = {"help": self.helper}
        self.db = Database(None)
        self.db.save = Mock(return_value=True)
        self.enter_patch(patch.object(hikka, "validators", validators, create=True))
        self.answer = self.enter_patch(patch.object(utils, "answer", new_callable=AsyncMock))

    def enter_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    async def helper(self):
        pass

    async def test_mixed_case_alias_removed_from_memory_and_database(self):
        settings = CoreMod()
        settings._db = self.db
        settings.allmodules = self.modules
        settings.strings = lambda key: "{}"
        settings.set("aliases", {"MyAlias": "help"})
        self.modules.add_aliases(settings.get("aliases"))
        self.assertEqual(self.modules.dispatch("MYALIAS")[1], self.helper)
        await settings.delalias(".delalias myalias")
        self.assertEqual(settings.get("aliases"), {})
        self.assertFalse(self.modules.aliases)
        await settings.addalias(".addalias AbC HELP")
        self.assertEqual(settings.get("aliases"), {"abc": "help"})

    async def test_multiple_decorator_aliases(self):
        def command():
            pass

        command.aliases = ["hello", "hi"]
        self.modules.commands["greet"] = command
        self.assertEqual(self.modules.dispatch("HI"), ("greet", command))

    async def test_invalid_blacklist_does_not_modify_database(self):
        settings = CoreMod()
        settings._db = self.db
        settings.strings = lambda key: key
        for cmd in (settings.blacklist, settings.unblacklist):
            await cmd(".cmd one two three")
        self.db.save.assert_not_called()
        self.assertEqual(self.answer.await_count, 2)

    async def test_prefix_whitespace_and_layout(self):
        dispatcher = CommandDispatcher.__new__(CommandDispatcher)
        dispatcher._modules = self.modules
        dispatcher._db = self.db
        dispatcher._external_bl = []
        dispatcher._cached_usernames = []
        dispatcher._handle_ratelimit = AsyncMock(return_value=True)
        dispatcher._handle_tags = AsyncMock(return_value=False)
        dispatcher.security = SimpleNamespace(check=AsyncMock(return_value=True))
        event = SimpleNamespace(
            out=True, audio=False, sticker=False, dice=False, via_bot_id=None,
            message=SimpleNamespace(out=True, is_channel=False, entities=[], message=".   ")
        )
        with patch.object(utils, "get_chat_id", return_value=1):
            self.assertFalse(await dispatcher._handle_command(event))
            for text in (".  help Hello", "юрудз Hello"):
                event.message.message = text
                result = await dispatcher._handle_command(event)
                self.assertEqual(result[0].message, ".help Hello")
                self.assertEqual(result[3], self.helper)

    async def test_invalid_fconfig_and_removing_selection(self):
        module = LidFaxConfigMod()
        module.strings = lambda key: "error: {}"
        config = ModuleConfig(
            ConfigValue("n", 3, validator=validators.Integer()),
            ConfigValue("flags", [1, 2], validator=validators.MultiChoice([1, 2])),
        )
        module.lookup = Mock(return_value=SimpleNamespace(config=config))
        await module.fconfig(".fconfig test n <oops>")
        self.assertEqual(config["n"], 3)
        self.assertIn("&lt;oops&gt;", self.answer.call_args.args[1])
        del config._config["flags"]._save_marker
        module.inline__configure_option = AsyncMock()
        await module._multi_choice_set_value(AsyncMock(), "test", "flags", 1)
        self.assertEqual(config["flags"], [2])
        self.assertTrue(config._config["flags"]._save_marker)
