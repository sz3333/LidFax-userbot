"""Local JSON storage shared by the startup config and the account database."""

import json
import os
import tempfile
from pathlib import Path


def write_json(path: Path, data: dict) -> None:
    """Keep the previous file intact if serialization or writing fails."""
    path = path.resolve()
    temp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    )
    try:
        with temp:
            json.dump(data, temp, indent=4)
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)
