"""Check startup configuration without connecting to Telegram."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import hikka


class StartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_data_root_and_port_precedence(self):
        stubs = {
            name: MagicMock()
            for name in (
                "lidfaxtl", "lidfaxtl.errors", "lidfaxtl.network.connection",
                "lidfaxtl.password", "lidfaxtl.sessions", "lidfaxtl.tl.functions.account",
                "lidfaxtl.tl.functions.auth", "hikka.database", "hikka.loader",
                "hikka.utils", "hikka.version", "hikka.dispatcher", "hikka.qr",
                "hikka.secure", "hikka.tl_cache", "hikka.translations", "hikka.web",
            )
        }
        stubs["hikka.version"].__version__ = (1, 0, 0)
        with tempfile.TemporaryDirectory() as root, patch.dict(sys.modules, stubs), patch.dict(
            vars(hikka)
        ), patch.dict(os.environ, {}, clear=True), patch("os.popen"):
            path = Path(root) / "new" / "data"
            args = ["hikka", "--data-root", str(path), "--no-web"]
            with patch.object(sys, "argv", args):
                from hikka import main

                self.assertTrue(path.is_dir())
                self.assertIn(main.hikka.arguments.port, range(1, 65536))
                main.save_config_key("port", 8123)
                main.save_config_key("disable_custom_emojis", True)
                self.assertEqual(json.loads((path / "config.json").read_text())["port"], 8123)
                self.assertEqual(main.Hikka().arguments.port, 8123)
                self.assertFalse(stubs["lidfaxtl"].extensions.html.CUSTOM_EMOJIS)
            with patch.object(sys, "argv", args + ["--port", "9000"]):
                self.assertEqual(main.Hikka().arguments.port, 9000)
