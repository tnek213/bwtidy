"""Which master password each backup file is encrypted with, as generations
(docs/explanation/login.md, The backups after a master password change).

A generation is a random id that stands for one master password. A login that finds the master
password changed starts a new one. Each backup file is recorded with the generation it was
written or last re-encrypted under, so a listing tells the old backups (those of an earlier
generation) without a scrypt pass. A file the state does not know counts as old until one
decrypt with the master password at a login settles it (check_unknown). The ids are random:
nothing stored here can be tested against a password.
"""

import json
import logging
import re
import secrets
import sqlite3
import threading
from pathlib import Path

from bwtidy.backups.crypto import decrypts_with
from bwtidy.backups.files import BackupError, BackupInfo, list_backups
from bwtidy.db import (
    ASK_PREVIOUS_PASSWORD,
    BACKUP_GENERATION,
    BACKUP_GENERATIONS,
    HIDDEN_IDENTITY_ROTATED,
    Database,
)
from bwtidy.protocol import backup_time

log = logging.getLogger(__name__)

## the generation of a file that did not open with the master password of its check, so it is
## old under every generation until an earlier master password opens it
EARLIER = "earlier"
GENERATION_ID = re.compile(r"[0-9a-f]{16}")


class BackupGenerations:
    """The generations of the master password and of the backup files, in the settings table.

    current is the running session's generation, in RAM, None while locked. Every change of the
    map runs under one thread lock, since the re-encryption records from a thread while a
    backup records from the event loop.
    """

    def __init__(self, db: Database, directory: Path) -> None:
        self.db = db
        self.directory = directory
        self.current: str | None = None
        self._lock = threading.Lock()

    def start(self, changed: bool) -> bool:
        """Set the session's generation: the stored one, or a new one when the master password
        changed or none is stored. Whether a new one started."""
        stored = self.db.get_setting(BACKUP_GENERATION)
        if stored is not None and GENERATION_ID.fullmatch(stored):
            if not changed:
                self.current = stored
                return False
        else:
            ## Without the generation, prior records cannot distinguish current from old.
            self.db.delete_setting(BACKUP_GENERATIONS)
        self.current = secrets.token_hex(8)
        self.db.set_setting(BACKUP_GENERATION, self.current)
        log.info("A new generation of the master password started")
        return True

    def end(self) -> None:
        self.current = None

    def begin(self, password: str, changed: bool, identity_missing: bool = False) -> None:
        """A login's part: start the session's generation (a new one when the master password
        changed, which also asks for the previous one), then check the files the state does
        not know. Runs in a thread. When the settings table cannot be used it is only logged."""
        try:
            changed = changed or self.db.get_setting(HIDDEN_IDENTITY_ROTATED) is not None
            if identity_missing and not changed:
                self.db.delete_setting(BACKUP_GENERATIONS)
            self.start(changed)
            if changed:
                self.ask()
                self.db.delete_setting(HIDDEN_IDENTITY_ROTATED)
            self.check_unknown(password)
        except (OSError, sqlite3.Error) as error:
            log.warning("Could not read or store the generations of the backups: %s", error)

    def begin_migrated(self, opened: list[str], earlier: list[str]) -> None:
        """A login's part after the migration of the tool note's plain passwords: the files
        that open with the master password now are of the session's generation, the others
        old. Runs in a thread. When the settings table cannot be used it is only logged."""
        try:
            self.start(False)
            self.record(opened, self.current or "")
            self.record(earlier, EARLIER)
            self.db.delete_setting(HIDDEN_IDENTITY_ROTATED)
        except (OSError, sqlite3.Error) as error:
            log.warning("Could not read or store the generations of the backups: %s", error)

    def known(self) -> dict[str, str]:
        """The generation of each file the state knows, by name."""
        known = {}
        for name, (generation, revision) in self._read().items():
            if self._revision(name) == revision:
                known[name] = generation
        return known

    def _read(self) -> dict[str, tuple[str, str]]:
        stored = self.db.get_setting(BACKUP_GENERATIONS)
        if stored is None:
            return {}
        try:
            found = json.loads(stored)
        except ValueError:
            return {}
        if not isinstance(found, dict):
            return {}
        return {
            name: (entry[0], entry[1])
            for name, entry in found.items()
            if isinstance(entry, list)
            and len(entry) == 2
            and all(isinstance(part, str) for part in entry)
            and (entry[0] == EARLIER or GENERATION_ID.fullmatch(entry[0]))
            and backup_time(name) is not None
        }

    def _revision(self, name: str) -> str | None:
        ## The name is reused by an atomic rewrite or by a copied-in backup.
        try:
            stat = (self.directory / name).stat()
        except FileNotFoundError:
            return None
        return f"{stat.st_dev}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}"

    def record(self, names: list[str], generation: str) -> None:
        """Record the files as written under the generation. The map keeps only files the
        directory still holds, so a deleted backup leaves nothing behind."""
        self._record(
            {
                name: (generation, revision)
                for name in names
                if (revision := self._revision(name)) is not None
            }
        )

    def _record(self, checked: dict[str, tuple[str, str]]) -> None:
        if not checked:
            return
        with self._lock:
            known = self._read()
            known.update(checked)
            present = {b.name for b in list_backups(self.directory)}
            kept = {name: entry for name, entry in known.items() if name in present}
            self.db.set_setting(BACKUP_GENERATIONS, json.dumps(kept, sort_keys=True))

    def record_current(self, names: list[str]) -> None:
        """Record the files under the session's generation, nothing while locked."""
        if self.current is not None:
            self.record(names, self.current)

    def old(self) -> list[BackupInfo]:
        """The old backups, newest first: every file not of the session's generation, a file
        the state does not know among them. Empty while locked."""
        if self.current is None:
            return []
        known = self.known()
        return [b for b in list_backups(self.directory) if known.get(b.name) != self.current]

    def unknown(self) -> list[str]:
        """The files the state knows nothing about, newest first."""
        known = self.known()
        return [b.name for b in list_backups(self.directory) if b.name not in known]

    def check_unknown(self, password: str) -> None:
        """Decrypt each file the state does not know with the master password once and record
        what it showed: the session's generation, or EARLIER. A file that cannot be read stays
        unknown. Runs in a thread."""
        current = self.current
        if current is None:
            return
        checked: dict[str, tuple[str, str]] = {}
        opened = 0
        for name in self.unknown():
            revision = self._revision(name)
            if revision is None:
                continue
            try:
                found = decrypts_with(self.directory / name, password)
            except BackupError as error:
                log.warning("Could not read the backup %s: %s", name, error.detail)
                continue
            checked[name] = (current if found else EARLIER, revision)
            opened += int(found)
        self._record(checked)
        if checked:
            log.info(
                "Checked %d backups this account did not know: %d open with the master password",
                len(checked),
                opened,
            )

    @property
    def asked(self) -> bool:
        """Whether a login found a changed master password and the user has not chosen
        Continue without it since."""
        return self.db.get_setting(ASK_PREVIOUS_PASSWORD) is not None

    def ask(self) -> None:
        self.db.set_setting(ASK_PREVIOUS_PASSWORD, "1")

    def skip(self) -> None:
        """Continue without it: the prompt stops, every backup stays as it is."""
        self.db.delete_setting(ASK_PREVIOUS_PASSWORD)
