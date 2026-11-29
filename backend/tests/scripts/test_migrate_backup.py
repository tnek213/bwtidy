import io
import json
import os
import stat
import zipfile
from pathlib import Path

import pytest

from bwtidy.backups.reader import BackupContents

ATTACHMENT = "item-attachments/active/dummy.txt"
ARCHIVED = "raw/archived.json"
ACTIVE = {
    "id": "active",
    "name": "Example login",
    "attachments": [{"id": "attachment", "fileName": "dummy.txt", "size": "65"}],
}
TRASHED = {"id": "trashed", "name": "Example note", "deletedDate": "2026-01-01"}
FOLDER = {"id": "folder", "name": "Example folder"}
COLLECTION = {"id": "collection", "name": "Example collection"}
ORG = {"id": "org", "name": "Example organization"}


def zipped(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.comment = b"Synthetic fixture"
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


@pytest.fixture
def migration(load_script):
    return load_script("migrate-backup")


@pytest.fixture
def members() -> dict[str, bytes]:
    listings = {
        "items": [ACTIVE],
        "trash": [TRASHED],
        "folders": [{"id": None, "name": "No Folder"}, FOLDER],
        "collections": [COLLECTION],
        "organizations": [ORG],
    }
    return {
        "personal-export.zip": zipped({"data.json": b'{"items": []}'}),
        "org-org-export.json": b'{"items": []}',
        ATTACHMENT: b"dummy content",
        "RESTORE.md": b"Synthetic manual",
        **{f"raw/{key}.json": json.dumps(records).encode() for key, records in listings.items()},
    }


def test_migration_preserves_original_members_and_makes_records_readable(
    migration, tmp_path: Path, members: dict[str, bytes]
):
    source = tmp_path / "legacy.zip"
    destination = tmp_path / "current.zip"
    original = zipped(members)
    source.write_bytes(original)

    assert migration.main([str(source), str(destination)]) == 0

    assert source.read_bytes() == original
    if os.name == "posix":
        assert stat.S_IMODE(destination.stat().st_mode) == 0o600
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(destination) as after:
        assert after.comment == before.comment
        assert after.namelist() == [*before.namelist(), ARCHIVED]
        assert {name: after.read(name) for name in before.namelist()} == members
        assert json.loads(after.read(ARCHIVED)) == []

    contents = BackupContents(destination.name, destination.read_bytes())
    assert contents.items == {"active": ACTIVE}
    assert contents.trash == {"trashed": TRASHED}
    assert contents.folder_names == {"folder": FOLDER["name"]}
    assert contents.collection_names == {"collection": COLLECTION["name"]}
    assert contents.archived == {}
    assert contents.attachment_bytes(ATTACHMENT) == b"dummy content"


@pytest.mark.parametrize(
    ("name", "replacement"),
    [
        ("raw/trash.json", None),
        ("raw/folders.json", b"{}"),
        ("raw/items.json", b"[null]"),
        ("raw/items.json", b"["),
        ("raw/items.json", b'[{"id": "same"}, {"id": "same"}]'),
        ("personal-export.zip", b"broken"),
        ("personal-export.zip", zipped({"data.json": b"{}"})),
        ("org-org-export.json", None),
        ("org-org-export.json", b'{"items": {}}'),
        ("org-org-export.json", b'{"encrypted": true, "items": []}'),
        (ATTACHMENT, None),
        (ATTACHMENT, b"x" * 16),
        (ARCHIVED, b"[]"),
        ("../outside", b"unsafe"),
    ],
)
def test_migration_rejects_malformed_or_current_members(
    migration, tmp_path: Path, members: dict[str, bytes], name: str, replacement: bytes | None
):
    if replacement is None:
        del members[name]
    else:
        members[name] = replacement
    assert_rejected(migration, tmp_path, zipped(members))


def assert_rejected(migration, tmp_path: Path, original: bytes):
    source = tmp_path / "legacy.zip"
    destination = tmp_path / "current.zip"
    source.write_bytes(original)
    with pytest.raises(SystemExit) as error:
        migration.main([str(source), str(destination)])
    assert error.value.code == 1
    assert source.read_bytes() == original
    assert not destination.exists()


def test_migration_rejects_a_truncated_zip(migration, tmp_path: Path, members: dict[str, bytes]):
    assert_rejected(migration, tmp_path, zipped(members)[:-32])


def test_migration_rejects_a_corrupt_member(migration, tmp_path: Path, members: dict[str, bytes]):
    original = zipped(members).replace(b"dummy content", b"dummy changed")
    assert_rejected(migration, tmp_path, original)


def test_migration_rejects_duplicate_members(migration, tmp_path: Path, members: dict[str, bytes]):
    buffer = io.BytesIO(zipped(members))
    with zipfile.ZipFile(buffer, "a") as archive, pytest.warns(UserWarning, match="Duplicate name"):
        archive.writestr("raw/items.json", "[]")
    assert_rejected(migration, tmp_path, buffer.getvalue())


@pytest.mark.parametrize("in_place", [False, True])
def test_migration_refuses_an_existing_destination(
    migration, tmp_path: Path, members: dict[str, bytes], in_place: bool
):
    source = tmp_path / "legacy.zip"
    original = zipped(members)
    source.write_bytes(original)
    destination = source if in_place else tmp_path / "current.zip"
    if not in_place:
        destination.write_bytes(b"keep me")

    with pytest.raises(SystemExit) as error:
        migration.main([str(source), str(destination)])

    assert error.value.code == 1
    assert source.read_bytes() == original
    assert destination.read_bytes() == (original if in_place else b"keep me")
