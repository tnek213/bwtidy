"""attach.py and check.py of docs/restore.md in an account without premium, with a fake bw.

Without premium bw lists the items that are not archived for `bw list items --archived`,
and it refuses an attachment of a personal item with "Premium status is required to use
this feature.". The programs then find the archived items by the ids in bw's CLI state and
say which attachments need premium. Without that state they stop with one line, unless
the premium flags of the state or the listings show that the account has premium. That bw
behaves so is test_backup_import.py's to check on the dev vault.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support.restore_doc import programs

ROOT = Path(__file__).resolve().parents[3]
PROGRAMS = programs((ROOT / "docs" / "restore.md").read_text())

## the fake bw answers from the JSON file in FAKE_BW and logs each call there as well
FAKE_BW = f"""#!{sys.executable}
import json, os, sys
path = os.environ["FAKE_BW"]
with open(path) as file:
    vault = json.load(file)
args = sys.argv[1:]
with open(path + ".calls", "a") as log:
    log.write(json.dumps(args) + "\\n")
if args[:2] == ["list", "items"]:
    print(json.dumps(vault["archived" if "--archived" in args else "items"]))
elif args[0] == "list":
    print("[]")
elif args[:2] == ["get", "item"]:
    print(json.dumps(vault["by_id"][args[2]]))
elif args[:2] == ["create", "attachment"]:
    if vault["premium"]:
        print("{{}}")
    else:
        sys.stderr.write("Premium status is required to use this feature.\\n")
        sys.exit(1)
"""

ACTIVE = {"id": "new-active", "type": 2, "name": "Active", "notes": "active"}
ARCHIVED = {
    "id": "new-archived",
    "type": 2,
    "name": "Shelved",
    "notes": "archived",
    "archivedDate": "2026-01-01T00:00:00.000Z",
}
BACKUP = [
    {**ACTIVE, "id": "old-active"},
    {
        **ARCHIVED,
        "id": "old-archived",
        "attachments": [{"id": "att-1", "fileName": "shelved.txt"}],
    },
]
## what bw's CLI state holds for the account, encrypted values left out
STATE = {
    "user_1_ciphers_ciphers": {
        "new-active": {"id": "new-active"},
        "new-archived": {"id": "new-archived", "archivedDate": ARCHIVED["archivedDate"]},
        "new-binned": {
            "id": "new-binned",
            "archivedDate": ARCHIVED["archivedDate"],
            "deletedDate": "2026-02-01T00:00:00.000Z",
        },
    }
}
## the premium flags of bw's CLI state, which bw goes by to list archived items
PROFILE = "user_1_billing_accountProfile"
UNKNOWN = {"no ciphers": {}}
NO_STATE = "bw lists archived items only for an account with premium."
UNREADABLE = "bw's CLI state is in BITWARDENCLI_APPDATA_DIR but holds no item list"


def flags(premium: bool) -> dict:
    return {PROFILE: {"hasPremiumPersonally": premium, "hasPremiumFromAnyOrganization": False}}


@pytest.fixture
def restore_dir(tmp_path: Path) -> Path:
    """The restore directory of docs/restore.md with the backup items and a fake bw."""
    for name in "attach.py", "check.py":
        (tmp_path / name).write_text(PROGRAMS[name])
    for name in "folders", "collections", "organizations":
        (tmp_path / "raw").mkdir(exist_ok=True)
        (tmp_path / "raw" / f"{name}.json").write_text("[]")
    (tmp_path / "backup.json").write_text(json.dumps(BACKUP))
    (tmp_path / "item-attachments" / "old-archived").mkdir(parents=True)
    (tmp_path / "item-attachments" / "old-archived" / "shelved.txt").write_text("archived\n")
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "bw"
    fake.write_text(FAKE_BW)
    fake.chmod(0o755)
    return tmp_path


def run(
    restore_dir: Path,
    name: str,
    premium: bool,
    state: dict | str | None,
    only_archived: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run the program name on backup.json against an account listed as bw lists it.

    With only_archived the account holds the archived item alone. A str state is written
    to data.json as it is."""
    active = [] if only_archived else [ACTIVE]
    vault = {
        "items": active,
        "archived": [ARCHIVED] if premium else active,
        "by_id": {"new-archived": ARCHIVED},
        "premium": premium,
    }
    (restore_dir / "vault.json").write_text(json.dumps(vault))
    env = {
        **os.environ,
        "PATH": f"{restore_dir / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "FAKE_BW": str(restore_dir / "vault.json"),
    }
    env.pop("BITWARDENCLI_APPDATA_DIR", None)
    if state is not None:
        appdata = restore_dir / "bw"
        appdata.mkdir(exist_ok=True)
        text = state if isinstance(state, str) else json.dumps(state)
        (appdata / "data.json").write_text(text)
        env["BITWARDENCLI_APPDATA_DIR"] = str(appdata)
    return subprocess.run(
        [sys.executable, name, "backup.json"],
        cwd=restore_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def calls(restore_dir: Path) -> list[list[str]]:
    log = restore_dir / "vault.json.calls"
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_attach_finds_the_archived_item_by_the_cli_state_and_says_it_needs_premium(
    restore_dir: Path,
):
    done = run(restore_dir, "attach.py", premium=False, state=STATE)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "attachment att-1 of backup item old-archived is on a personal item and needs "
        "premium, it is not uploaded"
    ]
    assert done.stderr == ""
    ## the archived item in the trash is left out, as step 6 brings it back
    assert ["get", "item", "new-binned"] not in calls(restore_dir)


def test_check_counts_each_item_once_without_premium(restore_dir: Path):
    done = run(restore_dir, "check.py", premium=False, state=STATE)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "the account: 2 items, 0 attachments",
        "the backup:  2 items, 1 attachments",
    ]


def stopped_with(done: subprocess.CompletedProcess[str], restore_dir: Path, start: str):
    assert done.returncode == 1
    assert done.stdout == ""
    lines = done.stderr.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith(start)
    assert not [c for c in calls(restore_dir) if c[0] in ("create", "edit")]
    return lines[0]


@pytest.mark.parametrize("name", ["attach.py", "check.py"])
@pytest.mark.parametrize("only_archived", [False, True], ids=["some active", "only archived"])
def test_without_premium_and_cli_state_the_program_stops_with_one_line(
    restore_dir: Path, name: str, only_archived: bool
):
    done = run(restore_dir, name, premium=False, state=None, only_archived=only_archived)
    line = stopped_with(done, restore_dir, NO_STATE)
    assert "Set BITWARDENCLI_APPDATA_DIR as step 3 does" in line


@pytest.mark.parametrize("name", ["attach.py", "check.py"])
@pytest.mark.parametrize(
    "state",
    [UNKNOWN, {**UNKNOWN, **flags(False)}, "not json", []],
    ids=["unknown key", "unknown key and flags", "no json", "no object"],
)
@pytest.mark.parametrize("only_archived", [False, True], ids=["some active", "only archived"])
def test_a_cli_state_without_an_item_list_stops_with_its_own_line(
    restore_dir: Path, name: str, state: dict | str, only_archived: bool
):
    done = run(restore_dir, name, premium=False, state=state, only_archived=only_archived)
    line = stopped_with(done, restore_dir, UNREADABLE)
    assert "bw that step 3 installs" in line
    assert "as step 3 does" not in line


@pytest.mark.parametrize("name", ["attach.py", "check.py"])
def test_without_premium_the_only_archived_item_is_found_by_the_cli_state(
    restore_dir: Path, name: str
):
    done = run(
        restore_dir, name, premium=False, state={**STATE, **flags(False)}, only_archived=True
    )
    assert done.returncode == 0, done.stderr
    assert ["get", "item", "new-archived"] in calls(restore_dir)


@pytest.mark.parametrize(
    "state",
    [None, STATE, {**UNKNOWN, **flags(True)}],
    ids=["no state", "state", "unknown key and flags"],
)
@pytest.mark.parametrize("only_archived", [False, True], ids=["some active", "only archived"])
def test_with_premium_the_listing_alone_finds_the_archived_item(
    restore_dir: Path, state: dict | None, only_archived: bool
):
    done = run(restore_dir, "attach.py", premium=True, state=state, only_archived=only_archived)
    assert done.returncode == 0, done.stderr
    uploaded = "attachment att-1 of backup item old-archived is on item new-archived"
    assert done.stdout.splitlines() == [uploaded]
    assert ["get", "item", "new-archived"] not in calls(restore_dir)


@pytest.mark.parametrize("state", [UNKNOWN, "not json"], ids=["unknown key", "no json"])
def test_with_premium_shown_by_the_listings_an_unreadable_state_changes_nothing(
    restore_dir: Path, state: dict | str
):
    done = run(restore_dir, "check.py", premium=True, state=state)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "the account: 2 items, 0 attachments",
        "the backup:  2 items, 1 attachments",
    ]
