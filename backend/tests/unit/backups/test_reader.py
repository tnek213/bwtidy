"""BackupReader keeps the last backup it read and drops one that arrives after a clear."""

import io
import json
import threading
import zipfile
from pathlib import Path

import pytest

from bwtidy.backups import reader as reader_module
from bwtidy.backups.reader import BackupContents, BackupReader
from tests.support.writes_helpers import damaged_member

NAME = "20261026T120000Z.zip.age"
OTHER = "20261027T120000Z.zip.age"


def _zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("raw/items.json", json.dumps([{"id": "i1", "name": "One"}]))
        archive.writestr("raw/trash.json", "[]")
        archive.writestr("raw/archived.json", json.dumps([{"id": "i2", "name": "Two"}]))
    return buffer.getvalue()


class PausedDecrypt:
    """Stands in for decrypt_backup: waits for release() once it has started."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.proceed = threading.Event()

    def __call__(self, path: Path, password: str) -> bytes:
        self.started.set()
        assert self.proceed.wait(5)
        return _zip()


@pytest.fixture
def reader(tmp_path: Path) -> BackupReader:
    for name in (NAME, OTHER):
        (tmp_path / name).write_bytes(b"age")
    return BackupReader(tmp_path, lambda: "pw")


def _read_paused(reader: BackupReader, paused: PausedDecrypt, name: str = NAME) -> threading.Thread:
    thread = threading.Thread(target=reader.read, args=(name,))
    thread.start()
    assert paused.started.wait(5)
    return thread


def test_a_read_without_a_clear_keeps_the_contents(reader: BackupReader, monkeypatch):
    monkeypatch.setattr(reader_module, "decrypt_backup", lambda path, password: _zip())
    contents = reader.read(NAME)
    assert reader._last is contents


@pytest.mark.parametrize("ender", ["clear", "forget"])
def test_a_read_in_flight_across_a_clear_is_dropped(reader: BackupReader, monkeypatch, ender):
    paused = PausedDecrypt()
    monkeypatch.setattr(reader_module, "decrypt_backup", paused)
    thread = _read_paused(reader, paused)
    if ender == "clear":
        reader.clear()
    else:
        reader.forget(NAME)
    paused.proceed.set()
    thread.join(5)
    assert reader._last is None


def test_a_read_after_a_clear_is_kept(reader: BackupReader, monkeypatch):
    monkeypatch.setattr(reader_module, "decrypt_backup", lambda path, password: _zip())
    reader.clear()
    contents = reader.read(NAME)
    assert reader._last is contents


def test_the_contents_hold_the_archived_items_apart():
    contents = BackupContents(NAME, _zip())
    assert list(contents.items) == ["i1"]
    assert list(contents.archived) == ["i2"]


def test_a_backup_without_its_archived_listing_is_damaged():
    """The backup layout has one current format (docs/restore.md, What a backup holds)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("raw/items.json", "[]")
        archive.writestr("raw/trash.json", "[]")
    with pytest.raises(ValueError, match="is damaged"):
        BackupContents(NAME, buffer.getvalue())


def _backup(**listings: str) -> bytes:
    """A synthetic backup zip whose listings are the given JSON texts, by member stem."""
    members = {"items": "[]", "trash": "[]", "archived": "[]", **listings}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for stem, text in members.items():
            archive.writestr(f"raw/{stem}.json", text)
    return buffer.getvalue()


MALFORMED = [
    ("items", '{"i1": {"id": "i1"}}'),
    ("items", "[null]"),
    ("items", '["i1"]'),
    ("items", '[{"id": ["i1"]}]'),
    ("trash", '"i1"'),
    ("trash", '[{"id": 1}]'),
    ("archived", "3"),
    ("archived", "null"),
    ("folders", '{"f1": "Work"}'),
    ("folders", "null"),
    ("folders", '[{"id": "f1", "name": ["Work"]}]'),
    ("collections", "[null]"),
    ("collections", '[{"id": {"c": 1}, "name": "Team"}]'),
    ("items", '[{"id": "i1", "name": 1}]'),
    ("trash", '[{"id": "i1", "folderId": ["f1"]}]'),
    ("archived", '[{"id": "i1", "organizationId": {}}]'),
    ("items", '[{"id": "i1", "collectionIds": "c1"}]'),
    ("items", '[{"id": "i1", "collectionIds": [1]}]'),
    ("items", '[{"id": "i1", "attachments": {}}]'),
    ("items", '[{"id": "i1", "attachments": {"a1": "codes.txt"}}]'),
    ("trash", '[{"id": "i1", "attachments": ["codes.txt"]}]'),
    ("items", '[{"id": "i1", "attachments": [{"id": "a1"}]}]'),
    ("archived", '[{"id": "i1", "attachments": [{"id": null, "fileName": "codes.txt"}]}]'),
    ("items", '[{"id": "i1", "attachments": [{"id": "a1", "fileName": 3}]}]'),
]


@pytest.mark.parametrize(("stem", "text"), MALFORMED)
def test_a_backup_with_a_malformed_listing_is_damaged(stem, text):
    with pytest.raises(ValueError, match="is damaged"):
        BackupContents(NAME, _backup(**{stem: text}))


def test_the_fields_a_restore_reads_may_be_null_or_missing():
    items = [
        {"id": "i1", "name": "One", "folderId": "f1", "organizationId": "o1"},
        {"id": "i2", "name": None, "folderId": None, "collectionIds": ["c1"]},
        {"id": "i3", "collectionIds": None, "attachments": None},
        {"id": "i4", "attachments": [{"id": "a1", "fileName": "codes.txt", "size": "14"}]},
    ]
    contents = BackupContents(NAME, _backup(items=json.dumps(items)))
    assert list(contents.items) == ["i1", "i2", "i3", "i4"]


@pytest.mark.parametrize("damage", ["data", "encrypted", "method"])
@pytest.mark.parametrize("member", ["raw/items.json", "raw/folders.json", "item-attachments/i1/a"])
def test_a_backup_with_a_member_that_does_not_read_is_damaged(member, damage):
    buffer = io.BytesIO(_backup(folders='[{"id": "f1", "name": "Work"}]'))
    with zipfile.ZipFile(buffer, "a") as archive:
        archive.writestr("item-attachments/i1/a", b"attachment bytes " * 8)
    with pytest.raises(ValueError, match="is damaged"):
        BackupContents(NAME, damaged_member(buffer.getvalue(), member, damage))


def test_the_folder_sentinel_with_a_null_id_is_left_out():
    folders = [{"id": None, "name": "No Folder"}, {"id": "f1", "name": "Work"}]
    contents = BackupContents(NAME, _backup(folders=json.dumps(folders)))
    assert contents.folder_names == {"f1": "Work"}


def test_a_backup_without_its_optional_listings_has_no_names():
    contents = BackupContents(NAME, _backup(items=json.dumps([{"id": "i1", "name": "One"}])))
    assert list(contents.items) == ["i1"]
    assert (contents.folder_names, contents.collection_names) == ({}, {})
