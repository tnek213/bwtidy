"""The ids of the archived items, in the trash and outside it, read from bw's CLI state
(bw/cli_state.py)."""

from pathlib import Path

import pytest

from bwtidy.bw import CliStateError, cli_archived_ids, cli_archived_trash_ids
from tests.support.cli_state import write_cli_state

ARCHIVED = "2026-10-21T10:00:00.000Z"
DELETED = "2026-10-22T10:00:00.000Z"


CIPHERS = [
    {"id": "both", "archivedDate": ARCHIVED, "deletedDate": DELETED},
    {"id": "archived", "archivedDate": ARCHIVED},
    {"id": "trashed", "deletedDate": DELETED},
    {"id": "active"},
]


def test_only_archived_items_in_the_trash_are_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    write_cli_state(tmp_path, monkeypatch, CIPHERS)
    assert cli_archived_trash_ids() == {"both"}


def test_the_archived_items_are_named_apart_by_the_trash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    write_cli_state(tmp_path, monkeypatch, CIPHERS)
    named = cli_archived_ids()
    assert (named.trash, named.outside) == ({"both"}, {"archived"})


def test_without_appdata_nothing_is_named(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("BITWARDENCLI_APPDATA_DIR", raising=False)
    assert cli_archived_trash_ids() == set()
    assert cli_archived_ids().outside == set()


def test_a_missing_state_file_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("BITWARDENCLI_APPDATA_DIR", str(tmp_path))
    with pytest.raises(CliStateError, match="cannot read bw's CLI state"):
        cli_archived_trash_ids()


def test_a_state_that_is_no_object_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "data.json").write_text("[]")
    monkeypatch.setenv("BITWARDENCLI_APPDATA_DIR", str(tmp_path))
    with pytest.raises(CliStateError, match="not a JSON object"):
        cli_archived_trash_ids()
