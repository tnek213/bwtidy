"""docs/restore.py in an account without premium, with a fake bw.

Without premium bw lists the items that are not archived for `bw list items --archived`,
and it refuses an attachment of a personal item with "Premium status is required to use
this feature.". The script then finds the archived items by the ids in bw's CLI state and
says which attachments need premium. Without that state it stops with one line, unless
the premium flags of the state or the listings show that the account has premium. That bw
behaves so is test_backup_import.py's to check on the dev vault.

Each run here is a second run: the account already holds what the import brought, and the
script pairs, uploads and counts.
"""

import json
import subprocess
from pathlib import Path

import pytest

from tests.support.restore_script import QUIET, FakeAccount, problems, run_script, write_backup

ACTIVE = {"id": "new-active", "type": 2, "name": "Active", "notes": "active"}
ARCHIVED = {
    "id": "new-archived",
    "type": 2,
    "name": "Shelved",
    "notes": "archived",
    "archivedDate": "2026-01-01T00:00:00.000Z",
}
BINNED = {
    **ARCHIVED,
    "id": "new-binned",
    "name": "Binned",
    "deletedDate": "2026-02-01T00:00:00.000Z",
}
BACKUP_ACTIVE = {**ACTIVE, "id": "old-active"}
BACKUP_ARCHIVED = {
    **ARCHIVED,
    "id": "old-archived",
    "attachments": [{"id": "att-1", "fileName": "shelved.txt"}],
}
## what bw's CLI state holds for the account, encrypted values left out
STATE = {
    "user_1_ciphers_ciphers": {
        "new-active": {"id": "new-active"},
        "new-archived": {"id": "new-archived", "archivedDate": ARCHIVED["archivedDate"]},
        "new-binned": {
            "id": "new-binned",
            "archivedDate": ARCHIVED["archivedDate"],
            "deletedDate": BINNED["deletedDate"],
        },
    }
}
## the premium flags of bw's CLI state, which bw goes by to list archived items
PROFILE = "user_1_billing_accountProfile"
UNKNOWN = {"no ciphers": {}}
NO_STATE = "bw lists archived items only for an account with premium."
UNREADABLE = "bw's CLI state is in BITWARDENCLI_APPDATA_DIR but holds no item list"
NEEDS_PREMIUM = (
    "attachment att-1 of backup item old-archived: needs premium on a personal item, not uploaded"
)


def flags(premium: bool) -> dict:
    return {PROFILE: {"hasPremiumPersonally": premium, "hasPremiumFromAnyOrganization": False}}


@pytest.fixture
def restore_dir(tmp_path: Path) -> Path:
    """The unzipped backup, with the progress of a run that imported its export."""
    directory = tmp_path / "restore"
    write_backup(
        directory,
        [BACKUP_ACTIVE],
        archived=[BACKUP_ARCHIVED],
        files={"old-archived/shelved.txt": b"archived\n"},
    )
    (directory / "restore-progress.json").write_text(
        json.dumps(
            {
                "account": {"server": "https://vault.bitwarden.com", "email": "", "id": None},
                "imported": ["personal"],
            }
        )
    )
    return directory


def run(
    restore_dir: Path,
    premium: bool,
    state: dict | list | str | None,
    only_archived: bool = False,
) -> tuple[subprocess.CompletedProcess[str], FakeAccount]:
    """Run the script against an account that bw lists as it does with or without premium.

    With only_archived the account holds the archived item alone, and the one in the trash.
    A str state is written to data.json as it is, None writes no data.json."""
    store = ([] if only_archived else [ACTIVE]) + [ARCHIVED, BINNED]
    account = FakeAccount(restore_dir.parent, store, premium=premium)
    if state is not None:
        text = state if isinstance(state, str) else json.dumps(state)
        (account.appdata / "data.json").write_text(text)
    return run_script(restore_dir, account, *QUIET), account


def changes(account: FakeAccount) -> list[list[str]]:
    return [c for c in account.calls() if c[0] in ("create", "edit", "import")]


def test_the_archived_item_is_found_by_the_cli_state_and_needs_premium(restore_dir: Path):
    done, account = run(restore_dir, premium=False, state=STATE)
    assert done.returncode == 0, done.stderr
    needs, differ = problems(done)
    assert needs == NEEDS_PREMIUM
    assert differ.startswith("They differ.")
    assert "  2 of 2 paired" in done.stdout
    assert done.stderr == ""
    ## the archived item in the trash is left out, as the trash import brings it back
    assert ["get", "item", "new-binned"] not in account.calls()
    assert ["get", "item", "new-archived"] in account.calls()


def test_an_organization_with_only_archived_items_needs_confirmation(tmp_path: Path):
    directory = tmp_path / "restore"
    write_backup(directory, [BACKUP_ACTIVE])
    organization = {"id": "org-one", "name": "Example"}
    (directory / "raw" / "organizations.json").write_text(json.dumps([organization]))
    archived = {**ARCHIVED, "organizationId": organization["id"]}
    account = FakeAccount(tmp_path, [archived], premium=False)
    account.set(organizations=[organization])
    state = {"user_1_ciphers_ciphers": {archived["id"]: archived}}
    (account.appdata / "data.json").write_text(json.dumps(state))

    done = run_script(directory, account, *QUIET)

    assert done.returncode == 1
    assert problems(done) == ["Example is not empty, it holds 1 items."]
    assert "Import into them anyway?" in done.stderr
    assert not changes(account)


def test_the_count_takes_each_item_once_without_premium(restore_dir: Path):
    done, _ = run(restore_dir, premium=False, state=STATE)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert "  The account: 2 items, 0 attachments" in lines
    assert "  The backup:  2 items, 1 attachments" in lines


def stopped_with(done: subprocess.CompletedProcess[str], account: FakeAccount, start: str) -> str:
    assert done.returncode == 1
    lines = done.stderr.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith(start)
    assert not changes(account)
    return lines[0]


@pytest.mark.parametrize("only_archived", [False, True], ids=["some active", "only archived"])
def test_without_premium_and_cli_state_the_script_stops_with_one_line(
    restore_dir: Path, only_archived: bool
):
    done, account = run(restore_dir, premium=False, state=None, only_archived=only_archived)
    line = stopped_with(done, account, NO_STATE)
    assert "Unset BW_SESSION and BITWARDENCLI_APPDATA_DIR" in line


@pytest.mark.parametrize(
    "state",
    [UNKNOWN, {**UNKNOWN, **flags(False)}, "not json", []],
    ids=["unknown key", "unknown key and flags", "no json", "no object"],
)
@pytest.mark.parametrize("only_archived", [False, True], ids=["some active", "only archived"])
def test_a_cli_state_without_an_item_list_stops_with_its_own_line(
    restore_dir: Path, state: dict | list | str, only_archived: bool
):
    done, account = run(restore_dir, premium=False, state=state, only_archived=only_archived)
    line = stopped_with(done, account, UNREADABLE)
    assert "Install bw 2026." in line
    assert "Unset BW_SESSION" not in line


def test_without_premium_the_only_archived_item_is_found_by_the_cli_state(restore_dir: Path):
    done, account = run(
        restore_dir, premium=False, state={**STATE, **flags(False)}, only_archived=True
    )
    assert done.returncode == 0, done.stderr
    assert ["get", "item", "new-archived"] in account.calls()


@pytest.mark.parametrize(
    "state",
    [None, STATE, {**UNKNOWN, **flags(True)}],
    ids=["no state", "state", "unknown key and flags"],
)
@pytest.mark.parametrize("only_archived", [False, True], ids=["some active", "only archived"])
def test_with_premium_the_listing_alone_finds_the_archived_item(
    restore_dir: Path, state: dict | None, only_archived: bool
):
    done, account = run(restore_dir, premium=True, state=state, only_archived=only_archived)
    assert done.returncode == 0, done.stderr
    unpaired = ["backup item old-active: no imported item fits it"] if only_archived else []
    assert [p for p in problems(done) if not p.startswith("They differ.")] == unpaired
    assert "  1 uploaded, 0 already there" in done.stdout
    assert ["get", "item", "new-archived"] not in account.calls()
    [shelved] = [i for i in account.items() if i["id"] == "new-archived"]
    assert [a["fileName"] for a in shelved["attachments"]] == ["shelved.txt"]


@pytest.mark.parametrize("state", [UNKNOWN, "not json"], ids=["unknown key", "no json"])
def test_with_premium_shown_by_the_listings_an_unreadable_state_changes_nothing(
    restore_dir: Path, state: dict | str
):
    done, _ = run(restore_dir, premium=True, state=state)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert "  The account: 2 items, 1 attachments" in lines
    assert "  The backup:  2 items, 1 attachments" in lines
