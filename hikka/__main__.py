"""Entry point. Checks for user and starts main script"""

# ©️ Dan Gazizullin, 2021-2023
# This file is a part of Hikka Userbot
# 🌐 https://github.com/hikariatama/Hikka
# You can redistribute it and/or modify it under the terms of the GNU AGPLv3
# 🔑 https://www.gnu.org/licenses/agpl-3.0.html

import getpass
import os
import subprocess
import sys
from pathlib import Path

if sys.version_info < (3, 8):
    sys.exit("🚫 Error: you must use at least Python version 3.8.0")
if __package__ != "hikka":
    sys.exit("🚫 Run LidFax with python3 -m hikka")

from ._internal import restart

if (
    getpass.getuser() == "root"
    and "--root" not in sys.argv[1:]
    and all(trigger not in os.environ for trigger in {"DOCKER", "GOORM", "NO_SUDO"})
):
    print("🚫" * 15)
    print("You attempted to run LidFax on behalf of root user")
    print("Please, create a new user and restart script")
    print("If this action was intentional, pass --root argument instead")
    print("🚫" * 15)
    print()
    print("Type force_insecure to ignore this warning")
    print("Type no_sudo if your system has no sudo (Debian vibes)")
    inp = input("> ").strip().lower()
    if inp == "no_sudo":
        os.environ["NO_SUDO"] = "1"
        print("Added NO_SUDO in your environment variables")
    elif inp != "force_insecure":
        sys.exit(1)


def deps():
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--upgrade",
            "-q",
            "--disable-pip-version-check",
            "--no-warn-script-location",
            "-r",
            str(Path(__file__).resolve().parents[1] / "requirements.txt"),
        ],
        check=True,
    )


try:
    import lidfaxtl

    if tuple(map(int, lidfaxtl.__version__.split("."))) < (0, 9, 5):
        raise ImportError
except (ImportError, ValueError):
    print("🔄 Installing dependencies...")
    deps()
    restart()


try:
    from . import log

    log.init()

    from . import main
except ImportError as e:
    print(f"{str(e)}\n🔄 Attempting dependencies installation... Just wait ⏱")
    deps()
    restart()

os.environ.pop("HIKKA_DO_NOT_RESTART", None)
os.environ.pop("HIKKA_DO_NOT_RESTART2", None)

main.hikka.main()  # Execute main function
