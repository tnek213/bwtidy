"""Queued hidden values (docs/spec.md, MCP and the queue): age-encrypted while they wait.

A UI edit of a secret column is queued like any other edit, but SQLite never holds a plain
secret. So the value is encrypted to an age X25519 identity before it is stored, and decrypted
only when the entry is written. The identity itself lives in the settings table, encrypted
with the master password like the backups (scrypt), and is decrypted into RAM on every unlock.
Encrypting a value to the identity's recipient costs nothing noticeable, so only the unlock
pays the scrypt work.

The stored text holds one identity per line, the first one encrypts new values and every one
decrypts. A login whose master password does not open it keeps its ciphertext aside and starts
with a new identity. An earlier master password the user types later opens what was kept, and
its identities join the stored ones under the current master password, so the values queued
before the change can be written.
"""

import asyncio
import base64
import enum
import json
import logging
import sqlite3
from collections.abc import Sequence

import pyrage

from bwtidy import passphrase
from bwtidy.db import HIDDEN_IDENTITY, HIDDEN_IDENTITY_KEPT, Database

log = logging.getLogger(__name__)

## the reason an entry fails while the identity it was queued under waits for an earlier password
NEEDS_EARLIER = (
    "the queued hidden value was queued before the master password changed, type an earlier "
    "master password at a yellow Restore in the Change log to write it"
)


class HiddenValueError(Exception):
    """A queued hidden value cannot be decrypted (the identity is not the one it was made for)."""


class Unlocked(enum.Enum):
    """What the unlock found in the settings table."""

    ## the stored identity opened with the master password (or with an older one it was moved
    ## from)
    OPENED = "opened"
    ## nothing was stored, a new identity was made
    CREATED = "created"
    ## the stored identity opened with no password given: it was kept aside, a new one made
    KEPT_ASIDE = "kept aside"
    ## the settings table cannot be used, the identity lives in RAM only
    UNAVAILABLE = "unavailable"


class HiddenValues:
    """The age identities for queued hidden values, stored encrypted, unlocked into RAM."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._identities: list[pyrage.x25519.Identity] = []
        ## whether identities wait for an earlier master password, as the last unlock found
        self._kept = False

    @property
    def unlocked(self) -> bool:
        return bool(self._identities)

    @property
    def recipient(self) -> str | None:
        """The public half, so a test can tell the identity survived a re-encryption."""
        return str(self._identities[0].to_public()) if self._identities else None

    @property
    def kept(self) -> bool:
        """Whether identities wait for an earlier master password."""
        return self._kept

    async def unlock(self, password: str, older: Sequence[str] = ()) -> Unlocked:
        """Decrypt the stored identities with the master password, or create one.

        An identity that opens only with one of the older passwords (the passwords an earlier
        version kept in the tool note, newest first) is stored again under the master password.
        One that opens with none is kept aside for an earlier master password (recover), and a
        new identity takes its place: the values queued under it fail at the commit until then.
        The scrypt work runs in a thread. When the settings table cannot be used, the identity
        lives in RAM only (the queue cannot store entries then either).
        """
        try:
            found, identities, kept = await asyncio.to_thread(self._load_or_create, password, older)
        except (OSError, sqlite3.Error) as error:
            log.warning("Could not read or store the identity for hidden values: %s", error)
            self._identities = [pyrage.x25519.Identity.generate()]
            self._kept = False
            return Unlocked.UNAVAILABLE
        self._identities = identities
        self._kept = kept
        return found

    def _load_or_create(
        self, password: str, older: Sequence[str]
    ) -> tuple[Unlocked, list[pyrage.x25519.Identity], bool]:
        kept = _kept_list(self.db.get_setting(HIDDEN_IDENTITY_KEPT))
        stored = self.db.get_setting(HIDDEN_IDENTITY)
        if stored is not None:
            ciphertext = base64.b64decode(stored)
            identities = _open(ciphertext, password)
            if identities is not None:
                return Unlocked.OPENED, identities, bool(kept)
            for old_password in older:
                if old_password == password:
                    continue
                identities = _open(ciphertext, old_password)
                if identities is not None:
                    self._store(identities, password)
                    log.info("The identity for queued hidden values was re-encrypted")
                    return Unlocked.OPENED, identities, bool(kept)
            kept = [stored, *kept]
            self.db.set_setting(HIDDEN_IDENTITY_KEPT, json.dumps(kept))
            log.info(
                "The identity for queued hidden values does not open with the master password,"
                " it is kept for an earlier one"
            )
        identities = [pyrage.x25519.Identity.generate()]
        self._store(identities, password)
        found = Unlocked.CREATED if stored is None else Unlocked.KEPT_ASIDE
        return found, identities, bool(kept)

    def _store(self, identities: list[pyrage.x25519.Identity], password: str) -> None:
        plain = "\n".join(str(identity) for identity in identities)
        ciphertext = passphrase.encrypt(plain.encode(), password)
        self.db.set_setting(HIDDEN_IDENTITY, base64.b64encode(ciphertext).decode())

    async def recover(self, earlier: str, password: str) -> bool:
        """Try an earlier master password on every identity kept aside. Those it opens join the
        identities in RAM and are stored under the master password. Whether any opened. The
        scrypt work runs in a thread."""
        if not self._identities or not self._kept:
            return False
        try:
            opened, left = await asyncio.to_thread(self._recover, earlier, password)
        except (OSError, sqlite3.Error) as error:
            log.warning("Could not read or store the identity for hidden values: %s", error)
            return False
        self._kept = left
        return opened

    def _recover(self, earlier: str, password: str) -> tuple[bool, bool]:
        kept = _kept_list(self.db.get_setting(HIDDEN_IDENTITY_KEPT))
        recovered: list[pyrage.x25519.Identity] = []
        left: list[str] = []
        for stored in kept:
            identities = _open(base64.b64decode(stored), earlier)
            if identities is None:
                left.append(stored)
            else:
                recovered.extend(identities)
        if not recovered:
            return False, bool(left)
        known = {str(identity) for identity in self._identities}
        merged = [*self._identities, *(i for i in recovered if str(i) not in known)]
        self._store(merged, password)
        if left:
            self.db.set_setting(HIDDEN_IDENTITY_KEPT, json.dumps(left))
        else:
            self.db.delete_setting(HIDDEN_IDENTITY_KEPT)
        self._identities = merged
        log.info("An earlier master password opened an identity for queued hidden values")
        return True, bool(left)

    def clear(self) -> None:
        self._identities = []
        self._kept = False

    def encrypt(self, value: str) -> str:
        """The armored age ciphertext of a value, for the newest identity in RAM."""
        if not self._identities:
            raise HiddenValueError("no identity for hidden values, the vault is locked")
        recipient = self._identities[0].to_public()
        return pyrage.encrypt(value.encode(), [recipient], armored=True).decode()

    def decrypt(self, ciphertext: str) -> str:
        if not self._identities:
            raise HiddenValueError("no identity for hidden values, the vault is locked")
        try:
            return pyrage.decrypt(ciphertext.encode(), list(self._identities)).decode()
        except (pyrage.DecryptError, UnicodeDecodeError, ValueError):
            if self._kept:
                raise HiddenValueError(NEEDS_EARLIER) from None
            raise HiddenValueError(
                "the queued hidden value cannot be decrypted, it was queued under another identity"
            ) from None


def _kept_list(stored: str | None) -> list[str]:
    if stored is None:
        return []
    try:
        found = json.loads(stored)
    except ValueError:
        return []
    if not isinstance(found, list):
        return []
    return [value for value in found if isinstance(value, str)]


def _open(ciphertext: bytes, password: str) -> list[pyrage.x25519.Identity] | None:
    try:
        plain = passphrase.decrypt(ciphertext, password)
    except pyrage.DecryptError:
        return None
    try:
        lines = [line.strip() for line in plain.decode().splitlines() if line.strip()]
        identities = [pyrage.x25519.Identity.from_str(line) for line in lines]
    except (pyrage.IdentityError, UnicodeDecodeError, ValueError):
        return None
    return identities or None
