"""A stand-in for bw's CLI state file, which names every cipher by id (bw/cli_state.py)."""

import json
from pathlib import Path
from typing import Any

import pytest


def write_cli_state(
    appdata: Path, monkeypatch: pytest.MonkeyPatch, items: list[dict[str, Any]]
) -> None:
    """Write a data.json into appdata that names the items with their dates only, as bw keeps
    the rest encrypted, and point BITWARDENCLI_APPDATA_DIR at it."""
    appdata.mkdir(parents=True, exist_ok=True)
    ciphers = {
        item["id"]: {
            "id": item["id"],
            "name": "encrypted",
            "archivedDate": item.get("archivedDate"),
            "deletedDate": item.get("deletedDate"),
        }
        for item in items
    }
    (appdata / "data.json").write_text(json.dumps({"user-x_ciphers_ciphers": ciphers}))
    monkeypatch.setenv("BITWARDENCLI_APPDATA_DIR", str(appdata))
