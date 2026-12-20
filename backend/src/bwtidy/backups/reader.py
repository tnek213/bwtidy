"""A decrypted backup in RAM: BackupReader decrypts one with the session's password and keeps
the last one read, BackupContents holds its raw listings by item id and its attachments on
demand.

The reader keeps the last backup because the queue asks for the diff of a pending entry on
every listing and a decrypt costs about a second of scrypt. Nothing here puts a value into an
error message.
"""

import io
import json
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bwtidy.backups.collect import attachment_members
from bwtidy.backups.crypto import decrypt_backup
from bwtidy.backups.files import BackupError
from bwtidy.protocol import BACKUP_NAME

## what reading or testing a damaged member raises: zlib.error for compressed data that does
## not inflate, EOFError for data cut short, RuntimeError for an encrypted member and
## NotImplementedError for a compression method zipfile lacks
DAMAGED = (
    zipfile.BadZipFile,
    KeyError,
    ValueError,
    zlib.error,
    EOFError,
    RuntimeError,
    NotImplementedError,
)


def _objects(raw: bytes, *texts: str) -> list[dict[str, Any]]:
    """A listing's objects, ValueError when it is not a list of objects whose id and the
    named text keys are strings or null (the folder listing holds a sentinel with a null id).
    """
    listed = json.loads(raw)
    if not isinstance(listed, list):
        raise ValueError("not a list")
    for o in listed:
        if not isinstance(o, dict):
            raise ValueError("not an object")
        for key in ("id", *texts):
            if not isinstance(o.get(key), str | None):
                raise ValueError(f"{key} is not a string")
    return listed


def _items(raw: bytes) -> list[dict[str, Any]]:
    """An item listing's objects, ValueError when a field the restore reads has the wrong type:
    the texts, collectionIds a list of strings, attachments a list of objects with a string id
    and file name."""
    listed = _objects(raw, "name", "folderId", "organizationId")
    for item in listed:
        collection_ids = item.get("collectionIds")
        if collection_ids is not None and (
            not isinstance(collection_ids, list)
            or not all(isinstance(c, str) for c in collection_ids)
        ):
            raise ValueError("collectionIds is not a list of strings")
        attachments = item.get("attachments")
        if attachments is None:
            continue
        if not isinstance(attachments, list):
            raise ValueError("attachments is not a list")
        for attachment in attachments:
            if not isinstance(attachment, dict):
                raise ValueError("an attachment is not an object")
            if not isinstance(attachment.get("id"), str):
                raise ValueError("an attachment id is not a string")
            if not isinstance(attachment.get("fileName"), str):
                raise ValueError("an attachment file name is not a string")
    return listed


def _names(archive: zipfile.ZipFile, member: str) -> dict[str, str]:
    """Id to name of a listing in a backup, empty when the backup lacks the listing."""
    if member not in archive.namelist():
        return {}
    listed = _objects(archive.read(member), "name")
    return {o["id"]: o["name"] for o in listed if o.get("id") and o.get("name")}


class BackupContents:
    """A decrypted backup: the raw listings by item id and the attachments on demand."""

    def __init__(self, name: str, plaintext: bytes) -> None:
        self.name = name
        self._zip = plaintext
        try:
            with zipfile.ZipFile(io.BytesIO(plaintext)) as archive:
                self._members = set(archive.namelist())
                ## the attachments too, so a restore that needs one is refused before it writes
                if archive.testzip() is not None:
                    raise ValueError("a member fails its CRC")
                items = _items(archive.read("raw/items.json"))
                trash = _items(archive.read("raw/trash.json"))
                archived = _items(archive.read("raw/archived.json"))
                self.folder_names = _names(archive, "raw/folders.json")
                self.collection_names = _names(archive, "raw/collections.json")
        except DAMAGED:
            raise ValueError(f"the backup {name} is damaged") from None
        self.items: dict[str, dict[str, Any]] = {i["id"]: i for i in items if i.get("id")}
        self.trash: dict[str, dict[str, Any]] = {i["id"]: i for i in trash if i.get("id")}
        ## the archived items, those in the trash too
        self.archived: dict[str, dict[str, Any]] = {i["id"]: i for i in archived if i.get("id")}

    def active_item(self, item_id: str) -> dict[str, Any] | None:
        """The item outside the trash, including an archived item."""
        item = self.items.get(item_id) or self.archived.get(item_id)
        if item is not None and not item.get("deletedDate"):
            return item
        return None

    def attachment_member(self, item: dict[str, Any], attachment: dict[str, Any]) -> str | None:
        """Where the backup holds an attachment of a backup item, None when it does not.

        item-attachments/<itemId>/<fileName>, with the attachment id in front of a file name
        used twice in one item, the way the backup wrote it (collect.attachment_members).
        """
        for listed, member in attachment_members(item):
            if listed.get("id") == attachment.get("id"):
                return member if member in self._members else None
        return None

    def attachment_bytes(self, member: str) -> bytes:
        with zipfile.ZipFile(io.BytesIO(self._zip)) as archive:
            return archive.read(member)


class BackupReader:
    """Decrypts backups with the session's password, keeping the last one read in RAM."""

    def __init__(self, directory: Path, password: Callable[[], str | None]) -> None:
        self.directory = directory
        self._password = password
        self._last: BackupContents | None = None
        self._generation = 0

    def read(self, name: str) -> BackupContents:
        """The contents of the named backup. Raises ValueError saying why it cannot be read."""
        if self._last is not None and self._last.name == name:
            return self._last
        if BACKUP_NAME.match(name) is None:
            raise ValueError(f"{name!r} is not a backup name")
        path = self.directory / name
        if not path.is_file():
            raise ValueError(f"the backup {name} does not exist")
        password = self._password()
        if password is None:
            raise ValueError("the vault is locked")
        generation = self._generation
        try:
            plaintext = decrypt_backup(path, password)
        except BackupError as error:
            if error.step == "decrypt":
                raise ValueError(
                    f"the backup {name} does not decrypt with the session's password"
                ) from None
            raise ValueError(f"the backup {name} cannot be read: {error.detail}") from None
        contents = BackupContents(name, plaintext)
        ## read runs in a thread: a clear or forget during the decrypt must not get the copy back
        if generation == self._generation:
            self._last = contents
        return contents

    def clear(self) -> None:
        self._generation += 1
        self._last = None

    def forget(self, name: str) -> None:
        """Drop the decrypted copy of the named backup, if it is the one in RAM."""
        self._generation += 1
        if self._last is not None and self._last.name == name:
            self._last = None
