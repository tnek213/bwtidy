"""The identity for queued hidden values (docs/architecture/secrets.md): one kept aside when the
master password changed, opened later by an earlier master password."""

import asyncio
import base64
import json
from pathlib import Path

import pyrage
import pytest

from bwtidy import passphrase
from bwtidy.db import HIDDEN_IDENTITY, HIDDEN_IDENTITY_KEPT, Database
from bwtidy.protocol import DB_FILE
from bwtidy.vault.hidden import NEEDS_EARLIER, HiddenValueError, HiddenValues, Unlocked

OLD = "the password before the change"
NEW = "the password after the change"


@pytest.fixture
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / DB_FILE)


def store(db: Database, identity: pyrage.x25519.Identity, password: str) -> None:
    """The identity as an earlier version stored it: one line, encrypted with the password."""
    sealed = passphrase.encrypt(str(identity).encode(), password)
    db.set_setting(HIDDEN_IDENTITY, base64.b64encode(sealed).decode())


def queued_for(identity: pyrage.x25519.Identity, value: str = "hidden") -> str:
    return pyrage.encrypt(value.encode(), [identity.to_public()], armored=True).decode()


def stored_lines(db: Database, password: str) -> list[str]:
    stored = db.get_setting(HIDDEN_IDENTITY)
    assert stored is not None
    return passphrase.decrypt(base64.b64decode(stored), password).decode().splitlines()


def test_an_identity_an_earlier_version_stored_opens_and_reads_its_values(db: Database):
    identity = pyrage.x25519.Identity.generate()
    store(db, identity, NEW)
    hidden = HiddenValues(db)
    assert asyncio.run(hidden.unlock(NEW)) is Unlocked.OPENED
    assert hidden.recipient == str(identity.to_public())
    assert hidden.decrypt(queued_for(identity)) == "hidden"
    assert not hidden.kept


def test_the_first_unlock_creates_one(db: Database):
    hidden = HiddenValues(db)
    assert asyncio.run(hidden.unlock(NEW)) is Unlocked.CREATED
    assert hidden.decrypt(hidden.encrypt("typed")) == "typed"
    assert len(stored_lines(db, NEW)) == 1


def test_a_changed_password_keeps_the_identity_aside(db: Database):
    identity = pyrage.x25519.Identity.generate()
    store(db, identity, OLD)
    before = db.get_setting(HIDDEN_IDENTITY)
    hidden = HiddenValues(db)
    assert asyncio.run(hidden.unlock(NEW)) is Unlocked.KEPT_ASIDE
    assert hidden.kept
    assert hidden.recipient != str(identity.to_public())
    assert json.loads(db.get_setting(HIDDEN_IDENTITY_KEPT) or "[]") == [[before, ""]]
    ## values queued under the kept one wait for an earlier master password
    with pytest.raises(HiddenValueError) as raised:
        hidden.decrypt(queued_for(identity))
    assert str(raised.value) == NEEDS_EARLIER
    ## new values work under the new identity
    assert hidden.decrypt(hidden.encrypt("typed")) == "typed"
    ## the next login with the same password opens the new one and still keeps the old
    again = HiddenValues(db)
    assert asyncio.run(again.unlock(NEW)) is Unlocked.OPENED
    assert again.kept


def test_an_earlier_password_opens_the_kept_identity(db: Database):
    identity = pyrage.x25519.Identity.generate()
    store(db, identity, OLD)
    hidden = HiddenValues(db)
    asyncio.run(hidden.unlock(NEW))
    new_value = hidden.encrypt("typed after")
    assert not asyncio.run(hidden.recover("wrong"))
    assert hidden.kept
    assert asyncio.run(hidden.recover(OLD))
    assert not hidden.kept
    assert json.loads(db.get_setting(HIDDEN_IDENTITY_KEPT) or "[]") == []
    assert hidden.decrypt(queued_for(identity)) == "hidden"
    assert hidden.decrypt(new_value) == "typed after"
    ## An older bwtidy still opens this setting as a single X25519 identity.
    [line] = stored_lines(db, NEW)
    assert str(pyrage.x25519.Identity.from_str(line).to_public()) == hidden.recipient
    again = HiddenValues(db)
    assert asyncio.run(again.unlock(NEW)) is Unlocked.OPENED
    assert again.decrypt(queued_for(identity)) == "hidden"
    assert again.decrypt(new_value) == "typed after"


def test_two_changes_keep_both_identities_for_their_passwords(db: Database):
    first = pyrage.x25519.Identity.generate()
    store(db, first, OLD)
    hidden = HiddenValues(db)
    asyncio.run(hidden.unlock("between"))
    second_value = hidden.encrypt("typed between")
    asyncio.run(hidden.unlock(NEW))
    assert len(json.loads(db.get_setting(HIDDEN_IDENTITY_KEPT) or "[]")) == 2
    assert asyncio.run(hidden.recover("between"))
    assert hidden.kept
    assert hidden.decrypt(second_value) == "typed between"
    with pytest.raises(HiddenValueError, match="earlier master password"):
        hidden.decrypt(queued_for(first))
    assert asyncio.run(hidden.recover(OLD))
    assert hidden.decrypt(queued_for(first)) == "hidden"


def test_older_passwords_of_the_migration_move_the_identity(db: Database):
    identity = pyrage.x25519.Identity.generate()
    store(db, identity, OLD)
    hidden = HiddenValues(db)
    assert asyncio.run(hidden.unlock(NEW, ["between", OLD])) is Unlocked.OPENED
    assert hidden.recipient == str(identity.to_public())
    assert stored_lines(db, NEW) == [str(identity)]
    assert db.get_setting(HIDDEN_IDENTITY_KEPT) is None


def test_recovered_identities_survive_another_password_change(db: Database):
    hidden = HiddenValues(db)
    asyncio.run(hidden.unlock(OLD))
    first = hidden.encrypt("queued before both changes")
    asyncio.run(hidden.unlock("between"))
    assert asyncio.run(hidden.recover(OLD))
    second = hidden.encrypt("queued between changes")
    asyncio.run(hidden.unlock(NEW))
    assert asyncio.run(hidden.recover("between"))
    assert hidden.decrypt(first) == "queued before both changes"
    assert hidden.decrypt(second) == "queued between changes"


def test_invalid_base64_in_kept_state_does_not_block_recovery(db: Database):
    hidden = HiddenValues(db)
    asyncio.run(hidden.unlock(OLD))
    queued = hidden.encrypt("queued before the change")
    asyncio.run(hidden.unlock(NEW))
    kept = json.loads(db.get_setting(HIDDEN_IDENTITY_KEPT) or "[]")
    db.set_setting(HIDDEN_IDENTITY_KEPT, json.dumps([["invalid base64!", ""], *kept]))
    assert asyncio.run(hidden.recover(OLD))
    assert hidden.decrypt(queued) == "queued before the change"
