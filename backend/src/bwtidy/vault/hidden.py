"""Queued hidden values (docs/spec.md, MCP and the queue): age-encrypted while they wait.

A UI edit of a secret column is queued like any other edit, but SQLite never holds a plain
secret. So the value is encrypted to an age X25519 identity before it is stored, and decrypted
only when the entry is written. The identity itself lives in the settings table, encrypted
with the master password like the backups (scrypt), and is decrypted into RAM on every unlock.
Encrypting a value to the identity's recipient costs nothing noticeable, so only the unlock
pays the scrypt work.

The master password opens the primary identity. It encrypts new values and any recovered
identities, which are kept separately so older releases can still read the primary identity.
A login that cannot open the primary identity keeps its ciphertext and any recovered identities
aside and starts with a new one. An earlier master password opens what was kept, so values
queued before the change can be written.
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
from bwtidy.db import (
    HIDDEN_IDENTITIES_RECOVERED,
    HIDDEN_IDENTITY,
    HIDDEN_IDENTITY_KEPT,
    HIDDEN_IDENTITY_ROTATED,
    Database,
)

log = logging.getLogger(__name__)

type KeptIdentity = tuple[str, str]

## the reason an entry fails while the identity it was queued under waits for an earlier password
NEEDS_EARLIER = (
    "the queued hidden value was queued before the master password changed, type an earlier "
    "master password at Earlier master password on the Queue page, then retry it"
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
        recovered = self.db.get_setting(HIDDEN_IDENTITIES_RECOVERED) or ""
        if stored is not None:
            identities = _open(stored, recovered, password)
            if identities is not None:
                return Unlocked.OPENED, identities, bool(kept)
            for old_password in older:
                if old_password == password:
                    continue
                identities = _open(stored, recovered, old_password)
                if identities is not None:
                    self.db.set_setting(HIDDEN_IDENTITY, _seal(identities[0], password))
                    log.info("The identity for queued hidden values was re-encrypted")
                    return Unlocked.OPENED, identities, bool(kept)
            kept.insert(0, (stored, recovered))
        identity = pyrage.x25519.Identity.generate()
        settings = {
            HIDDEN_IDENTITY: _seal(identity, password),
            HIDDEN_IDENTITIES_RECOVERED: "",
        }
        found = Unlocked.CREATED
        if stored is not None:
            settings[HIDDEN_IDENTITY_KEPT] = json.dumps(kept)
            settings[HIDDEN_IDENTITY_ROTATED] = "1"
            found = Unlocked.KEPT_ASIDE
            log.info(
                "The identity for queued hidden values does not open with the master password,"
                " it is kept for an earlier one"
            )
        self.db.set_settings(settings)
        return found, [identity], bool(kept)

    async def recover(self, earlier: str) -> bool:
        """Try an earlier password on kept identities. Encrypt those it opens to the primary
        identity and retain any that stay closed."""
        if not self._identities or not self._kept:
            return False
        try:
            kept = _kept_list(self.db.get_setting(HIDDEN_IDENTITY_KEPT))
            recovered, left = await asyncio.to_thread(_open_kept, kept, earlier)
            if not recovered:
                return False
            known = {str(identity): identity for identity in self._identities}
            for identity in recovered:
                known[str(identity)] = identity
            primary, *others = known.values()
            plain = "\n".join(str(identity) for identity in others).encode()
            sealed = pyrage.encrypt(plain, [primary.to_public()], armored=True)
            self.db.set_settings(
                {
                    HIDDEN_IDENTITIES_RECOVERED: sealed.decode(),
                    HIDDEN_IDENTITY_KEPT: json.dumps(left),
                }
            )
        except (OSError, sqlite3.Error) as error:
            log.warning("Could not read or store the identity for hidden values: %s", error)
            return False
        self._identities = [primary, *others]
        self._kept = bool(left)
        log.info("An earlier master password opened an identity for queued hidden values")
        return True

    def clear(self) -> None:
        self._identities = []
        self._kept = False

    def encrypt(self, value: str) -> str:
        """The armored age ciphertext of a value, for the newest identity in RAM."""
        if not self._identities:
            raise HiddenValueError("no identity for hidden values, the vault is locked")
        recipient = self._identities[0].to_public()
        return pyrage.encrypt(value.encode(), [recipient], armored=True).decode()

    def waits_for_earlier(self, ciphertext: str) -> bool:
        """Whether the value opens with none of the identities in RAM while some wait for an
        earlier master password. The decrypted value is dropped at once."""
        if not self._kept or not self._identities:
            return False
        try:
            pyrage.decrypt(ciphertext.encode(), list(self._identities))
        except (pyrage.DecryptError, ValueError):
            return True
        return False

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


def _kept_list(stored: str | None) -> list[KeptIdentity]:
    try:
        found = json.loads(stored or "[]")
    except ValueError:
        return []
    if not isinstance(found, list):
        return []
    return [
        (entry[0], entry[1])
        for entry in found
        if isinstance(entry, list)
        and len(entry) == 2
        and all(isinstance(part, str) for part in entry)
    ]


def _seal(identity: pyrage.x25519.Identity, password: str) -> str:
    ciphertext = passphrase.encrypt(str(identity).encode(), password)
    return base64.b64encode(ciphertext).decode()


def _open(stored: str, recovered: str, password: str) -> list[pyrage.x25519.Identity] | None:
    try:
        plain = passphrase.decrypt(base64.b64decode(stored, validate=True), password)
        primary = pyrage.x25519.Identity.from_str(plain.decode())
    except (pyrage.DecryptError, pyrage.IdentityError, ValueError):
        return None
    if not recovered:
        return [primary]
    try:
        extra = pyrage.decrypt(recovered.encode(), [primary]).decode()
        return [primary, *(pyrage.x25519.Identity.from_str(line) for line in extra.splitlines())]
    except (pyrage.DecryptError, pyrage.IdentityError, ValueError):
        return [primary]


def _open_kept(
    kept: list[KeptIdentity], earlier: str
) -> tuple[list[pyrage.x25519.Identity], list[KeptIdentity]]:
    recovered: list[pyrage.x25519.Identity] = []
    left: list[KeptIdentity] = []
    for primary, others in kept:
        identities = _open(primary, others, earlier)
        if identities is None:
            left.append((primary, others))
        else:
            recovered.extend(identities)
    return recovered, left
