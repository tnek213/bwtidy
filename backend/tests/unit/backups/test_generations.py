"""Which backups are old, as BackupGenerations keeps it across logins
(docs/explanation/login.md, The backups after a master password change)."""

import json
from pathlib import Path

import pytest

from bwtidy import passphrase
from bwtidy.backups.crypto import write_encrypted
from bwtidy.backups.generations import EARLIER, BackupGenerations
from bwtidy.db import (
    ASK_PREVIOUS_PASSWORD,
    BACKUP_GENERATION,
    BACKUP_GENERATIONS,
    HIDDEN_IDENTITY_ROTATED,
    Database,
)
from bwtidy.protocol import DB_FILE

OLD = "the password before the change"
NEW = "the password after the change"
NAMES = ["20260601T120000Z.zip.age", "20261026T120000Z.zip.age"]
COPIED = "20261101T120000Z.zip.age"


@pytest.fixture
def generations(tmp_path: Path) -> BackupGenerations:
    return BackupGenerations(Database(tmp_path / DB_FILE), tmp_path / "backups")


def write(generations: BackupGenerations, password: str, names: list[str] = NAMES) -> None:
    ## Renamed in as bwtidy writes a backup. A rewrite in place within one clock tick of the
    ## first write would keep inode, size and timestamps, which no real replacement does.
    for name in names:
        write_encrypted(generations.directory, name, name.encode(), password)


def old(generations: BackupGenerations) -> list[str]:
    return [b.name for b in generations.old()]


def stored_map(generations: BackupGenerations) -> dict[str, str]:
    records = json.loads(generations.db.get_setting(BACKUP_GENERATIONS) or "{}")
    return {name: entry[0] for name, entry in records.items()}


def count_decrypts(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    count = [0]
    decrypt = passphrase.decrypt

    def counting(ciphertext: bytes, password: str) -> bytes:
        count[0] += 1
        return decrypt(ciphertext, password)

    monkeypatch.setattr(passphrase, "decrypt", counting)
    return count


def test_the_first_login_starts_a_generation_and_checks_every_file(
    generations: BackupGenerations,
):
    write(generations, OLD)
    generations.begin(OLD, changed=False)
    first = generations.db.get_setting(BACKUP_GENERATION)
    assert first is not None and generations.current == first
    assert old(generations) == []
    assert stored_map(generations) == dict.fromkeys(NAMES, first)
    ## a random id, nothing of the password
    assert OLD not in json.dumps(stored_map(generations)) + first


def test_a_login_with_the_same_password_keeps_the_generation_and_opens_nothing(
    generations: BackupGenerations, monkeypatch: pytest.MonkeyPatch
):
    write(generations, OLD)
    generations.begin(OLD, changed=False)
    first = generations.current
    generations.end()
    assert old(generations) == []
    passes = count_decrypts(monkeypatch)
    generations.begin(OLD, changed=False)
    assert generations.current == first
    assert old(generations) == []
    assert passes == [0]


def test_a_changed_password_makes_every_earlier_backup_old_and_asks(
    generations: BackupGenerations, monkeypatch: pytest.MonkeyPatch
):
    write(generations, OLD)
    generations.begin(OLD, changed=False)
    first = generations.current
    passes = count_decrypts(monkeypatch)
    generations.begin(NEW, changed=True)
    assert generations.current != first
    assert old(generations) == list(reversed(NAMES))
    assert generations.asked
    ## the change alone opens no backup
    assert passes == [0]
    generations.skip()
    assert not generations.asked
    assert generations.db.get_setting(ASK_PREVIOUS_PASSWORD) is None
    ## continue without it deletes nothing
    assert sorted(p.name for p in generations.directory.iterdir()) == NAMES
    generations.begin(NEW, changed=False)
    assert not generations.asked
    assert old(generations) == list(reversed(NAMES))


def test_a_file_the_state_does_not_know_is_old_until_one_check(
    generations: BackupGenerations, monkeypatch: pytest.MonkeyPatch
):
    write(generations, NEW)
    generations.begin(NEW, changed=False)
    write(generations, NEW, [COPIED])
    write(generations, OLD, ["20261102T120000Z.zip.age"])
    assert old(generations) == ["20261102T120000Z.zip.age", COPIED]
    assert generations.unknown() == ["20261102T120000Z.zip.age", COPIED]
    passes = count_decrypts(monkeypatch)
    generations.begin(NEW, changed=False)
    assert passes == [2]
    assert old(generations) == ["20261102T120000Z.zip.age"]
    assert stored_map(generations)["20261102T120000Z.zip.age"] == EARLIER
    assert generations.unknown() == []
    generations.begin(NEW, changed=False)
    assert passes == [2]


def test_an_earlier_file_stays_old_in_every_later_generation(generations: BackupGenerations):
    write(generations, OLD)
    generations.begin(NEW, changed=False)
    assert old(generations) == list(reversed(NAMES))
    generations.begin(NEW, changed=True)
    assert old(generations) == list(reversed(NAMES))
    generations.record_current(NAMES[:1])
    assert old(generations) == [NAMES[1]]


def test_the_map_forgets_a_deleted_backup(generations: BackupGenerations):
    write(generations, NEW)
    generations.begin(NEW, changed=False)
    (generations.directory / NAMES[0]).unlink()
    write(generations, NEW, [COPIED])
    generations.record_current([COPIED])
    assert set(stored_map(generations)) == {NAMES[1], COPIED}


def test_while_locked_no_backup_is_old(generations: BackupGenerations):
    write(generations, OLD)
    assert generations.current is None
    assert old(generations) == []
    generations.record_current(NAMES)
    assert stored_map(generations) == {}


def test_a_settings_table_that_cannot_be_used_is_only_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    blocked = tmp_path / "file"
    blocked.write_text("")
    generations = BackupGenerations(Database(blocked / DB_FILE), tmp_path / "backups")
    generations.begin(NEW, changed=True)
    generations.begin_migrated(NAMES, [])
    assert "Could not read or store the generations of the backups" in caplog.text
    assert NEW not in caplog.text


@pytest.mark.parametrize("damage", ["missing generation", "invalid generation", "invalid map"])
def test_a_lost_or_damaged_map_is_rebuilt_from_files(
    generations: BackupGenerations, monkeypatch: pytest.MonkeyPatch, damage: str
):
    write(generations, NEW)
    write(generations, OLD, [COPIED])
    generations.begin(NEW, changed=False)
    if damage == "missing generation":
        generations.db.delete_setting(BACKUP_GENERATION)
    elif damage == "invalid generation":
        generations.db.set_setting(BACKUP_GENERATION, "broken")
    else:
        generations.db.set_setting(BACKUP_GENERATIONS, "{")
    passes = count_decrypts(monkeypatch)
    generations.begin(NEW, changed=False)
    assert old(generations) == [COPIED]
    assert passes == [3]
    assert not generations.asked
    generations.begin(NEW, changed=False)
    assert passes == [3]


def test_an_interrupted_login_still_starts_a_generation(generations: BackupGenerations):
    write(generations, OLD)
    generations.begin(OLD, changed=False)
    generations.skip()
    previous = generations.current
    ## The identity was rotated before the process stopped.
    generations.db.set_setting(HIDDEN_IDENTITY_ROTATED, "1")
    generations.begin(NEW, changed=False)
    assert generations.current != previous
    assert old(generations) == list(reversed(NAMES))
    assert generations.asked
    assert generations.db.get_setting(HIDDEN_IDENTITY_ROTATED) is None


def test_a_replacement_with_the_same_name_is_unknown(generations: BackupGenerations):
    write(generations, NEW)
    generations.begin(NEW, changed=False)
    write(generations, OLD, NAMES[:1])
    assert old(generations) == NAMES[:1]
    assert generations.unknown() == NAMES[:1]
    generations.begin(NEW, changed=False)
    assert old(generations) == NAMES[:1]
    assert generations.unknown() == []
