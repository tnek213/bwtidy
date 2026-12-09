"""A backup of the seeded dev vault imported into the empty restore account.

docs/restore.md (RESTORE.md in every backup) says how to bring a lost vault back from a
backup with the script restore.py that every backup holds beside it. The script imports the
personal export and every organization export (each into the organization of the same name),
finds each backup item's imported item by its content and uploads its attachments. This test
runs the restore.py of the backup zip itself as restore@bwtidy.test, with the unlocked session
of a CLI state of its own (so the app's login stays as it is) and options for its questions.
Then it finds each backup item's imported item with a matching of its own and compares what
arrived with the backup's raw/items.json. The restore account is emptied again before and
after, so the test runs again on the same stack.

Two personal notes named Twin, each with an attachment same.txt of other bytes, two notes
named Org twin equal in every compared leaf, one in Family's collection Shared and one in
Club's, each with an attachment codes.txt of other bytes, and a note in the trash with an
attachment are made in the dev vault for the backup and deleted for good right after it. So
are values the seeded vault lacks: an empty folder, a folder Work/Clients, an empty collection,
a login with reprompt, a boolean and a linked field and a URI match, a Family note in a folder,
one marked favorite (both per user, so no organization export holds them) and one in two
collections. So are three archived notes with an attachment each: a personal one, a Family
one and one in the trash.

Nothing here prints an item or a value: a mismatch names items and keys only.
"""

import base64
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, NamedTuple

import pytest
from support.app import App, Elsewhere
from support.cli import BW_TIMEOUT, PASSWORD, BwCli, set_premium

from bwtidy.backups.collect import RESTORE_DOC_COMMIT, attachment_members
from bwtidy.backups.crypto import decrypt_backup

pytestmark = pytest.mark.integration

## dev/README.md, Credentials: registered by scripts/dev-vault setup with an empty vault
RESTORE_EMAIL = "restore@bwtidy.test"
## dev/dev-vault.md, The fixture: both have a collection Shared
ORG_TWINS = {"Family": b"family\n", "Club": b"club\n"}

TWINS = {"first twin": b"one\n", "second twin": b"two\n"}
## the two attachments of one item whose names differ only in case, by file name
CASE_TWINS = {"Case.txt": b"upper case\n", "case.txt": b"lower case\n"}
SEEDED_ITEMS = 83
SEEDED_ATTACHMENTS = 4
## the twins, the org twins, the case twins' item, the four below and the two archived notes
## that are not in the trash (in raw/archived.json): the trashed notes are in neither file
MADE_ITEMS = 11
## one each for the twins, the org twins and those two archived notes, two for the case twins
MADE_ATTACHMENTS = 8
## archived notes made for the backup, by their notes: name, file name and bytes
ARCHIVED = {
    "shelved": ("Shelved", "shelved.txt", b"archived\n"),
    "org shelved": ("Org shelved", "org-shelved.txt", b"archived in Family\n"),
    "shelved and binned": ("Shelved and binned", "binned.txt", b"archived in the trash\n"),
}
EMPTY = "Empty"
CLIENTS = "Work/Clients"
## in the folder CLIENTS
PROBE = {
    "type": 1,
    "name": "Probe login",
    "notes": "probe",
    "reprompt": 1,
    "login": {"username": "probe", "uris": [{"uri": "https://bwtidy.example", "match": 3}]},
    "fields": [
        {"name": "remember", "value": "true", "type": 2},
        ## linked to the login's username
        {"name": "user", "value": None, "type": 3, "linkedId": 100},
    ],
}


class Placed(NamedTuple):
    """Where a Family item made for the backup is: its folder, favorite and collections."""

    folder: str | None = None
    favorite: bool = False
    collections: tuple[str, ...] = ("Shared",)


FAMILY_MADE = {
    "Org in folder": Placed(folder=CLIENTS),
    "Org favorite": Placed(favorite=True),
    "Org in two": Placed(collections=("Shared", "Youth")),
}

Item = dict[str, Any]

## what an import makes anew or what the key compares by name instead (docs/restore.py)
NOT_COMPARED = {
    "id",
    "revisionDate",
    "creationDate",
    "deletedDate",
    "archivedDate",
    "organizationId",
    "collectionIds",
    "folderId",
    "attachments",
}
## docs/restore.py, the trash: what bw import refuses or would take over from a trashed item
TRASH_DROPPED = ("id", "deletedDate", "folderId", "organizationId", "collectionIds")
## what restore.py prints for an attachment of a personal item in an account without premium
NEEDS_PREMIUM = ": needs premium on a personal item, not uploaded"
## and for an organization item whose folder name the account lacks
NO_FOLDER = " stays in its folder: the account has no folder of the name it had"


def leaves(value: Any, path: str = "") -> dict[str, Any]:
    """Every leaf below value by its path, null leaves left out.

    bw serve's listing (raw/items.json) leaves out null keys, the CLI's listing has them.
    """
    if isinstance(value, dict):
        result = {}
        for k, v in value.items():
            result.update(leaves(v, f"{path}.{k}" if path else k))
        return result
    if isinstance(value, list):
        result = {}
        for i, v in enumerate(value):
            result.update(leaves(v, f"{path}[{i}]"))
        return result
    return {} if value is None else {path: value}


def compared(item: Item) -> dict[str, Any]:
    """The leaves an import keeps as they were."""
    return leaves({k: v for k, v in item.items() if k not in NOT_COMPARED})


class Names:
    """Folder, collection and organization names by id, for one side of the import."""

    def __init__(self, folders: list[Item], collections: list[Item], orgs: list[Item]) -> None:
        self.folders = {f["id"]: f["name"] for f in folders if f.get("id")}
        self.collections = {c["id"]: c["name"] for c in collections}
        self.organizations = {o["id"]: o["name"] for o in orgs}
        assert len(set(self.organizations.values())) == len(orgs)

    def place(self, item: Item) -> str:
        org_id = item.get("organizationId")
        org = self.organizations.get(org_id, f"id {org_id}") if org_id else None
        return json.dumps([item.get("type"), item.get("name"), org])

    def key(self, item: Item) -> str:
        return json.dumps(
            [
                self.place(item),
                self.folders.get(item.get("folderId") or ""),
                sorted(self.collections.get(c, "") for c in item.get("collectionIds") or []),
                compared(item),
            ],
            sort_keys=True,
        )


@dataclass
class Matching:
    """Backup item id to imported item, and the backup items no imported item fits."""

    pairs: dict[str, Item] = field(default_factory=dict)
    unmatched: list[str] = field(default_factory=list)


def match(old: list[Item], new: list[Item], old_names: Names, new_names: Names) -> Matching:
    """Each backup item to the first unused imported item with the same content, else to the
    one unused imported item of its type, name and organization, as docs/restore.py does it."""
    by_key: dict[str, list[Item]] = defaultdict(list)
    for item in new:
        by_key[new_names.key(item)].append(item)
    result = Matching()
    used: set[str] = set()
    for item in old:
        candidates = by_key.get(old_names.key(item))
        if candidates:
            found = candidates.pop(0)
            result.pairs[item["id"]] = found
            used.add(found["id"])
    for item in old:
        if item["id"] in result.pairs:
            continue
        place = old_names.place(item)
        same = [n for n in new if n["id"] not in used and new_names.place(n) == place]
        if len(same) == 1:
            result.pairs[item["id"]] = same[0]
            used.add(same[0]["id"])
        else:
            result.unmatched.append(item["id"])
    return result


class Backup:
    """The decrypted backup, unzipped into a tmpfs directory as docs/restore.md does it."""

    def __init__(self, data: bytes, root: Path, made: dict[str, str]) -> None:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.members = archive.namelist()
            archive.extractall(root)
        ## kept beside the unzipped files until the restore is done, as docs/restore.md says
        (root / "backup.zip").write_bytes(data)
        self.root = root
        ## the twins' and the trashed note's ids in the dev vault, by their notes
        self.made = made

    def json(self, member: str) -> Any:
        return json.loads((self.root / member).read_text())

    def attachments(self, item: dict[str, Any]) -> list[tuple[str, bytes]]:
        """File name and bytes of every attachment of a backup item."""
        return sorted(
            (a["fileName"], (self.root / member).read_bytes())
            for a, member in attachment_members(item)
        )


class Restore:
    """The restore account through its own CLI state, unlocked."""

    def __init__(self, cli: BwCli, key: str) -> None:
        self.cli = cli
        self.key = key

    def run(self, *args: str) -> str:
        return self.cli.run(*args, session=self.key)

    def json(self, *args: str) -> Any:
        return self.cli.json(*args, session=self.key)

    def items(self) -> list[Item]:
        """The items that are not in the trash, the archived ones too."""
        return self.json("list", "items") + self.json("list", "items", "--archived")

    def org_ids(self) -> dict[str, str]:
        """Every organization's id by its name (dev/README.md: Restore, Family and Club)."""
        orgs = self.json("list", "organizations")
        by_name = {o["name"]: o["id"] for o in orgs}
        assert len(by_name) == len(orgs)
        return by_name

    def attachments(self, item: dict[str, Any], out: Path) -> list[tuple[str, bytes]]:
        """File name and bytes of every attachment of an imported item, downloaded."""
        result = []
        for attachment in item.get("attachments") or []:
            path = out / attachment["id"]
            self.run(
                "get",
                "attachment",
                attachment["id"],
                "--itemid",
                item["id"],
                "--output",
                str(path),
            )
            result.append((attachment["fileName"], path.read_bytes()))
            path.unlink()
        return sorted(result)

    def empty(self) -> None:
        """Delete every item, folder and collection of every organization for good."""
        self.run("sync")
        trash = self.json("list", "items", "--trash") + self.json(
            "list", "items", "--trash", "--archived"
        )
        for item in self.items() + trash:
            self.run("delete", "item", item["id"], "--permanent")
        for folder in self.json("list", "folders"):
            if folder["id"]:
                self.run("delete", "folder", folder["id"])
        for org_id in self.org_ids().values():
            for collection in self.json("list", "org-collections", "--organizationid", org_id):
                self.run("delete", "org-collection", collection["id"], "--organizationid", org_id)
        self.run("sync")


class Places:
    """The dev vault's organizations and their collections, by name."""

    def __init__(self, elsewhere: Elsewhere) -> None:
        key = elsewhere.key
        orgs = elsewhere.bw_cli.json("list", "organizations", session=key)
        self.orgs = {o["name"]: o["id"] for o in orgs}
        names = {o["id"]: o["name"] for o in orgs}
        self.collections: dict[tuple[str, str], str] = {
            (names[c["organizationId"]], c["name"]): c["id"]
            for c in elsewhere.bw_cli.json("list", "collections", session=key)
        }

    def __call__(self, org: str, *collections: str) -> dict[str, Any]:
        """organizationId and collectionIds of these collections of the organization."""
        return {
            "organizationId": self.orgs[org],
            "collectionIds": [self.collections[(org, c)] for c in collections],
        }


def make_probes(elsewhere: Elsewhere, places: Places, made: dict[str, str]) -> None:
    """The folders, the collection and the items of the values the seeded vault lacks."""
    elsewhere.folder(EMPTY)
    clients = elsewhere.folder(CLIENTS)
    elsewhere.collection(places.orgs["Family"], EMPTY)
    made["probe"] = elsewhere.item(**PROBE, folderId=clients)
    for name, placed in FAMILY_MADE.items():
        elsewhere.beat()
        note = {"type": 2, "name": name, "notes": name, "secureNote": {"type": 0}}
        folder = {"folderId": clients} if placed.folder else {}
        made[name] = elsewhere.item(
            **note, **places("Family", *placed.collections), **folder, favorite=placed.favorite
        )


def make_case_twins(elsewhere: Elsewhere, bw_cli: BwCli, tmp: Path, made: dict[str, str]) -> None:
    """The note with the case twins as its two attachments."""
    [(first, content), (second, other)] = CASE_TWINS.items()
    item_id = elsewhere.note_with_attachment("Case twins", first, content, "case twins")
    path = tmp / "case twins" / second
    path.parent.mkdir(parents=True)
    path.write_bytes(other)
    bw_cli.run(
        "create", "attachment", "--file", str(path), "--itemid", item_id, session=elsewhere.key
    )
    made["case twins"] = item_id


@pytest.fixture(scope="module")
def backup(app: App, bw_cli: BwCli) -> Iterator[Backup]:
    assert app.login().status_code == 200
    ## the login started a backup in the background, the one by hand comes after it
    app.settle()
    ## plain secrets, so in RAM only and gone afterwards, as docs/restore.md does it
    root = Path(tempfile.mkdtemp(prefix="bwtidy-restore.", dir="/dev/shm"))
    try:
        elsewhere = Elsewhere(app, bw_cli, root / "made")
        try:
            ## the app sees no request while the items are made, which takes long enough on
            ## a loaded host for the session to end on the heartbeat timeout: beat in between
            made: dict[str, str] = {}
            for notes, content in TWINS.items():
                elsewhere.beat()
                made[notes] = elsewhere.note_with_attachment("Twin", "same.txt", content, notes)
            elsewhere.beat()
            make_case_twins(elsewhere, bw_cli, root / "made", made)
            places = Places(elsewhere)
            for org, content in ORG_TWINS.items():
                elsewhere.beat()
                made[org] = elsewhere.note_with_attachment(
                    "Org twin", "codes.txt", content, "org twin", **places(org, "Shared")
                )
            elsewhere.beat()
            make_probes(elsewhere, places, made)
            elsewhere.beat()
            made["binned"] = elsewhere.note_with_attachment(
                "Binned", "codes.txt", b"from the trash\n", "binned"
            )
            elsewhere.trash(made["binned"])
            for notes, (item_name, file_name, content) in ARCHIVED.items():
                elsewhere.beat()
                place = places("Family", "Shared") if notes == "org shelved" else {}
                made[notes] = elsewhere.note_with_attachment(
                    item_name, file_name, content, notes, **place
                )
                elsewhere.archive(made[notes])
            elsewhere.trash(made["shelved and binned"])
            name = elsewhere.backup()
        finally:
            elsewhere.clean_up()
        shutil.rmtree(root / "made")
        data = decrypt_backup(app.data_dir / "backups" / name, PASSWORD)
        yield Backup(data, root / "backup", made)
    finally:
        shutil.rmtree(root)


@pytest.fixture(scope="module")
def restore(bw_cli: BwCli) -> Iterator[Restore]:
    appdata = tempfile.mkdtemp(prefix="bw-restore.")
    try:
        cli = BwCli(RESTORE_EMAIL, appdata)
        cli.ensure_logged_in()
        restore = Restore(cli, cli.unlock())
        restore.empty()
        try:
            yield restore
        finally:
            restore.empty()
            cli.run("logout")
    finally:
        shutil.rmtree(appdata)


def match_backup(backup: Backup, restore: Restore, trash: bool = False) -> Matching:
    """Every backup item (and trashed item with trash, as imported) to the item it became."""
    old = backup.json("raw/items.json") + not_trashed(backup.json("raw/archived.json"))
    if trash:
        old += [
            {**{k: v for k, v in i.items() if k not in TRASH_DROPPED}, "id": i["id"]}
            for i in trashed(backup)
        ]
    old_names = Names(
        backup.json("raw/folders.json"),
        backup.json("raw/collections.json"),
        backup.json("raw/organizations.json"),
    )
    restore.run("sync")
    new_names = Names(
        restore.json("list", "folders"),
        restore.json("list", "collections"),
        restore.json("list", "organizations"),
    )
    return match(old, restore.items(), old_names, new_names)


def not_trashed(items: list[Item]) -> list[Item]:
    return [i for i in items if not i.get("deletedDate")]


def trashed(backup: Backup) -> list[Item]:
    """The items in the trash as docs/restore.py takes them: the archived ones too."""
    archived = backup.json("raw/archived.json")
    return backup.json("raw/trash.json") + [i for i in archived if i.get("deletedDate")]


## what every run of the script answers by option, so it reads nothing from stdin
OPTIONS = ("--no-trash", "--hide-legacy-passwords", "--no-logout", "--keep-files")
## the result lines of the script's steps that upload attachments and set folders and favorites
UPLOADED = re.compile(r"  (\d+) uploaded, (\d+) already there")
SET = re.compile(r"  (\d+) set, (\d+) already right")


@dataclass
class Run:
    """What one run of the backup's restore.py printed, which names only ids and counts."""

    lines: list[str]
    stderr: str

    def problems(self) -> list[str]:
        """The lines the script marks as a problem, without the mark."""
        return [line[4:] for line in self.lines if line.startswith("  ! ")]

    def numbers(self, pattern: re.Pattern[str]) -> list[tuple[int, ...]]:
        """The numbers of each line of the pattern, in the order of the steps."""
        found = (pattern.fullmatch(line) for line in self.lines)
        return [tuple(int(n) for n in match.groups()) for match in found if match]


def run_restore(
    backup: Backup,
    restore: Restore,
    *options: str,
    stdin: str | None = None,
    where: Path | None = None,
    code: int = 0,
) -> Run:
    """Run the restore.py the backup holds in its directory (or in where) with the restore
    account's unlocked session, as the script takes it over from its environment."""
    assert restore.cli.appdata is not None
    env = {
        **os.environ,
        "BW_SESSION": restore.key,
        "BITWARDENCLI_APPDATA_DIR": restore.cli.appdata,
    }
    result = subprocess.run(
        ["python3", "restore.py", *options],
        cwd=where or backup.root,
        env=env,
        input=stdin,
        stdin=subprocess.DEVNULL if stdin is None else None,
        capture_output=True,
        text=True,
        timeout=BW_TIMEOUT * 8,
    )
    output = result.stdout + result.stderr
    ## neither the session key nor a password, never an item or bw's output of one
    assert restore.key not in output
    assert PASSWORD not in output
    ## stderr only holds the line of a stop or a traceback
    assert result.returncode == code, result.stderr
    assert not ((where or backup.root) / "upload").exists()
    return Run(result.stdout.splitlines(), result.stderr)


def script_module(backup: Backup) -> ModuleType:
    """The restore.py of the backup as a module, without running its main."""
    spec = importlib.util.spec_from_file_location("backup_restore", backup.root / "restore.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def import_exports(backup: Backup, restore: Restore) -> None:
    """The imports of restore.py done by hand: the personal export, then each organization's
    into the organization of the same name. The script's progress says it did them."""
    with zipfile.ZipFile(backup.root / "personal-export.zip") as personal:
        personal.extract("data.json", backup.root)
    restore.run("import", "bitwardenjson", str(backup.root / "data.json"))
    org_ids = restore.org_ids()
    script = script_module(backup)
    progress = script.Progress(str(backup.root), script.destination(restore.json("status")))
    progress.reset()
    progress.mark("personal")
    for org in backup.json("raw/organizations.json"):
        export = backup.root / f"org-{org['id']}-export.json"
        restore.run(
            "import", "bitwardenjson", str(export), "--organizationid", org_ids[org["name"]]
        )
        progress.mark(f"org {org['id']}")


@pytest.fixture(scope="module")
def first_run(backup: Backup, restore: Restore) -> Run:
    """The restore.py that the backup holds, run on the empty restore account."""
    script = (backup.root / "restore.py").read_text()
    ## the version the backup was written with is in the script it holds
    assert RESTORE_DOC_COMMIT not in script
    assert "Written for bwtidy " in script
    run = run_restore(backup, restore, *OPTIONS)
    assert not run.problems(), run.problems()
    return run


@pytest.fixture(scope="module")
def uploaded(first_run: Run) -> int:
    """How many attachments the script uploaded."""
    [(count, there)] = first_run.numbers(UPLOADED)
    assert there == 0
    return count


def org_items(raw: dict[str, Item]) -> int:
    return sum(1 for item in raw.values() if item.get("organizationId"))


def test_the_backup_holds_its_restore_script(backup: Backup):
    assert {"RESTORE.md", "restore.py"} <= set(backup.members)


@pytest.fixture(scope="module")
def raw(backup: Backup) -> dict[str, dict[str, Any]]:
    """The backup items that the exports bring back: the active ones, archived or not."""
    items = backup.json("raw/items.json") + not_trashed(backup.json("raw/archived.json"))
    return {i["id"]: i for i in items}


@pytest.fixture(scope="module")
def imported(backup: Backup, restore: Restore, uploaded: int) -> dict[str, dict[str, Any]]:
    """Every imported item by the id of the backup item it was matched to, with attachments."""
    matching = match_backup(backup, restore)
    assert not matching.unmatched, f"backup items no imported item fits: {matching.unmatched}"
    return matching.pairs


def names(listing: list[dict[str, Any]], ids: list[str] | None) -> list[str]:
    by_id = {e["id"]: e["name"] for e in listing}
    return sorted(by_id[i] for i in ids or [])


def differing(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """The paths whose values differ, never the values."""
    a, b = compared(old), compared(new)
    return sorted(p for p in a.keys() | b.keys() if a.get(p) != b.get(p))


def test_the_backup_holds_the_twins_and_the_trashed_note(backup: Backup, raw: dict):
    twins = [i for i in raw.values() if i["name"] == "Twin"]
    assert sorted(i["notes"] for i in twins) == sorted(TWINS)
    assert all([a["fileName"] for a in i["attachments"]] == ["same.txt"] for i in twins)
    [binned] = [i for i in backup.json("raw/trash.json") if i["name"] == "Binned"]
    assert binned["id"] == backup.made["binned"]
    org_twins = [i for i in raw.values() if i["name"] == "Org twin"]
    assert sorted(i["id"] for i in org_twins) == sorted(backup.made[o] for o in ORG_TWINS)
    assert len({json.dumps(compared(i), sort_keys=True) for i in org_twins}) == 1
    assert len(raw) == SEEDED_ITEMS + MADE_ITEMS


def test_the_backup_holds_the_org_items_folder_and_favorite(backup: Backup, raw: dict):
    """bw serve lists the user's own folder and favorite of an organization item."""
    folders = {f["id"]: f["name"] for f in backup.json("raw/folders.json") if f["id"]}
    in_folder = raw[backup.made["Org in folder"]]
    assert folders[in_folder["folderId"]] == CLIENTS
    assert not in_folder["favorite"]
    favorite = raw[backup.made["Org favorite"]]
    assert favorite["favorite"] and not favorite.get("folderId")
    exports = [
        backup.json(f"org-{o['id']}-export.json") for o in backup.json("raw/organizations.json")
    ]
    exported = {i["name"]: i for e in exports for i in e["items"]}
    ## which is why restore.py puts them back
    assert not exported["Org in folder"].get("folderId")
    assert not exported["Org favorite"]["favorite"]


def test_the_backup_holds_the_archived_notes_apart(backup: Backup):
    archived = {i["notes"]: i for i in backup.json("raw/archived.json")}
    assert archived.keys() == ARCHIVED.keys()
    for notes, (_, file_name, content) in ARCHIVED.items():
        assert archived[notes]["id"] == backup.made[notes]
        assert archived[notes]["archivedDate"]
        assert backup.attachments(archived[notes]) == [(file_name, content)]
    assert archived["shelved and binned"]["deletedDate"]
    listed = backup.json("raw/items.json") + backup.json("raw/trash.json")
    assert not {i["id"] for i in listed} & {backup.made[n] for n in ARCHIVED}


def test_an_archived_personal_item_comes_back_archived_with_its_attachment(
    backup: Backup, restore: Restore, imported: dict
):
    """The personal export holds its archivedDate, an organization export holds none, so
    the archived Family note comes back active (docs/restore.md, What does not come back)."""
    archived_ids = {i["id"] for i in restore.json("list", "items", "--archived")}
    shelved = imported[backup.made["shelved"]]
    assert shelved["id"] in archived_ids
    assert shelved["archivedDate"]
    org_shelved = imported[backup.made["org shelved"]]
    assert org_shelved["id"] not in archived_ids
    assert not org_shelved.get("archivedDate")
    out = backup.root.parent / "archived"
    out.mkdir()
    for notes in ("shelved", "org shelved"):
        _, file_name, content = ARCHIVED[notes]
        same = restore.attachments(imported[backup.made[notes]], out) == [(file_name, content)]
        assert same, f"{notes}: not its own file"


def test_every_attachment_is_uploaded(raw: dict, uploaded: int):
    assert uploaded == sum(len(i.get("attachments") or []) for i in raw.values())
    assert uploaded == SEEDED_ATTACHMENTS + MADE_ATTACHMENTS


def test_the_script_sets_the_folder_and_favorite_of_the_org_items_that_lack_them(
    backup: Backup, restore: Restore, raw: dict, first_run: Run, imported: dict
):
    """Only the two that lack them in the import, the other organization items are right."""
    assert first_run.numbers(SET) == [(2, org_items(raw) - 2)]
    folders = {f["id"]: f["name"] for f in restore.json("list", "folders") if f["id"]}
    in_folder = imported[backup.made["Org in folder"]]
    assert folders[in_folder["folderId"]] == CLIENTS
    assert imported[backup.made["Org favorite"]]["favorite"]


def test_every_item_is_back_once(restore: Restore, raw: dict, imported: dict):
    assert imported.keys() == raw.keys()
    assert len({i["id"] for i in imported.values()}) == len(raw)
    assert len(restore.items()) == len(raw)


def test_every_item_has_the_same_leaves(raw: dict, imported: dict):
    diffs = [
        f"{item['name']}: {path}"
        for item_id, item in sorted(raw.items())
        for path in differing(item, imported[item_id])
    ]
    assert not diffs, f"leaves the import changed or dropped: {diffs}"


def test_only_the_ids_and_dates_are_new(raw: dict, imported: dict):
    """What the import does not keep, beyond folders and collections compared by name."""
    for item_id, item in raw.items():
        new = imported[item_id]
        assert new["id"] != item_id
        assert new["revisionDate"] != item["revisionDate"]
    same_created = sum(
        1 for i, item in raw.items() if imported[i]["creationDate"] == item.get("creationDate")
    )
    assert same_created == 0
    assert {"id", "revisionDate", "creationDate"} <= NOT_COMPARED


def test_passkeys_and_password_history_come_back(raw: dict, imported: dict):
    """Two things a convertItem loses (docs/explanation/edits.md, Trash, never delete), so
    worth naming outright."""
    by_name = {i["name"]: (i, imported[item_id]) for item_id, i in raw.items()}
    old, new = by_name["Example Forge"]
    assert len(new["login"].get("fido2Credentials") or []) == 1
    assert (
        old["login"]["fido2Credentials"][0]["credentialId"]
        == (new["login"]["fido2Credentials"][0]["credentialId"])
    )
    for name in ("Example Mail", "Online bank", "Proxmox"):
        old, new = by_name[name]
        assert old.get("passwordHistory"), name
        same = old["passwordHistory"] == new.get("passwordHistory")
        assert same, f"{name}: the password history differs"


def test_items_are_in_the_same_folders(backup: Backup, restore: Restore, raw: dict, imported: dict):
    old_folders = backup.json("raw/folders.json")
    new_folders = restore.json("list", "folders")
    wrong = sorted(
        item["name"]
        for item_id, item in raw.items()
        if names(old_folders, [item["folderId"]] if item.get("folderId") else None)
        != names(new_folders, [n] if (n := imported[item_id].get("folderId")) else None)
    )
    assert not wrong, f"in another folder: {wrong}"


def org_name(listing: list[dict[str, Any]], item: dict[str, Any]) -> str | None:
    org_id = item.get("organizationId")
    return names(listing, [org_id])[0] if org_id else None


def test_org_items_are_in_the_org_of_the_same_name_and_the_same_collections(
    backup: Backup, restore: Restore, raw: dict, imported: dict
):
    old_orgs = backup.json("raw/organizations.json")
    new_orgs = restore.json("list", "organizations")
    old_collections = backup.json("raw/collections.json")
    new_collections = restore.json("list", "collections")
    wrong = []
    for item_id, item in sorted(raw.items()):
        new = imported[item_id]
        if org_name(old_orgs, item) != org_name(new_orgs, new):
            wrong.append(f"{item['name']}: organization")
        if names(old_collections, item.get("collectionIds")) != names(
            new_collections, new.get("collectionIds")
        ):
            wrong.append(f"{item['name']}: collections")
    assert not wrong, f"wrong place: {wrong}"
    ## Family's 10 items and Club's 1, plus one org twin in each
    by_org = sorted(o for i in imported.values() if (o := org_name(new_orgs, i)))
    ## and the archived Family note
    assert by_org == ["Club"] * 2 + ["Family"] * (12 + len(FAMILY_MADE))


def test_the_made_items_are_back_with_their_folder_favorite_and_collections(
    backup: Backup, restore: Restore, imported: dict
):
    folders = {f["id"]: f["name"] for f in restore.json("list", "folders") if f["id"]}
    collections = {c["id"]: c["name"] for c in restore.json("list", "collections")}
    for name, placed in FAMILY_MADE.items():
        new = imported[backup.made[name]]
        assert folders.get(new.get("folderId") or "") == placed.folder, name
        assert new["favorite"] == placed.favorite, name
        wanted = sorted(placed.collections)
        assert sorted(collections[c] for c in new["collectionIds"]) == wanted, name
    probe = imported[backup.made["probe"]]
    assert folders[probe["folderId"]] == CLIENTS


def test_reprompt_custom_fields_and_uri_match_come_back(backup: Backup, imported: dict):
    """Values the seeded vault lacks, compared leaf by leaf above and named here outright."""
    probe = imported[backup.made["probe"]]
    assert probe["reprompt"] == PROBE["reprompt"]
    assert [(f["name"], f["type"], f.get("linkedId")) for f in probe["fields"]] == [
        ("remember", 2, None),
        ("user", 3, 100),
    ]
    assert probe["fields"][0]["value"] == "true"
    assert [u.get("match") for u in probe["login"]["uris"]] == [3]


def test_every_folder_and_collection_is_back_by_name(backup: Backup, restore: Restore, imported):
    old = sorted(f["name"] for f in backup.json("raw/folders.json") if f["id"])
    new = sorted(f["name"] for f in restore.json("list", "folders") if f["id"])
    assert old == new == sorted(["Home", "Infra", "Work", EMPTY, CLIENTS])
    old_orgs = backup.json("raw/organizations.json")
    new_orgs = restore.json("list", "organizations")
    old = sorted((org_name(old_orgs, c), c["name"]) for c in backup.json("raw/collections.json"))
    new = sorted((org_name(new_orgs, c), c["name"]) for c in restore.json("list", "collections"))
    ## Family and Club each have a collection Shared, each lands in its own organization
    assert (
        old
        == new
        == sorted(
            [("Club", "Shared"), ("Family", "Shared"), ("Family", "Youth"), ("Family", EMPTY)]
        )
    )


def test_every_attachment_has_the_same_bytes_and_file_name(
    backup: Backup, restore: Restore, raw: dict, imported: dict
):
    out = backup.root.parent / "downloaded"
    out.mkdir()
    wrong = []
    count = 0
    for item_id, item in sorted(raw.items()):
        old = backup.attachments(item)
        new = restore.attachments(imported[item_id], out)
        same = old == new
        if not same:
            wrong.append(item["name"])
        count += len(new)
    assert not wrong, f"attachments not back as they were: {wrong}"
    assert count == SEEDED_ATTACHMENTS + MADE_ATTACHMENTS


def test_each_twin_gets_its_own_file(backup: Backup, restore: Restore, imported: dict):
    """Found by notes in the restore account, not through the matching under test."""
    restore.run("sync")
    twins = [i for i in restore.json("list", "items") if i["name"] == "Twin"]
    assert sorted(i["notes"] for i in twins) == sorted(TWINS)
    out = backup.root.parent / "twins"
    out.mkdir()
    for twin in twins:
        same = restore.attachments(twin, out) == [("same.txt", TWINS[twin["notes"]])]
        assert same, f"{twin['notes']}: not its own same.txt"


def test_the_case_twins_keep_their_names_and_bytes(
    backup: Backup, restore: Restore, raw: dict, imported: dict
):
    """From the backup's members through the unzipped files to the uploaded attachments."""
    item_id = backup.made["case twins"]
    expected = sorted(CASE_TWINS.items())
    members = sorted(m for m in backup.members if m.startswith(f"item-attachments/{item_id}/"))
    assert members == sorted(f"item-attachments/{item_id}/{name}" for name in CASE_TWINS)
    assert backup.attachments(raw[item_id]) == expected
    out = backup.root.parent / "case twins"
    out.mkdir()
    assert restore.attachments(imported[item_id], out) == expected


def test_each_org_twin_gets_its_own_organizations_file(
    backup: Backup, restore: Restore, imported: dict
):
    """Found by organization in the restore account, not through the matching under test."""
    restore.run("sync")
    new_orgs = restore.json("list", "organizations")
    twins = [i for i in restore.json("list", "items") if i["name"] == "Org twin"]
    assert sorted(org_name(new_orgs, i) or "" for i in twins) == sorted(ORG_TWINS)
    out = backup.root.parent / "org-twins"
    out.mkdir()
    for twin in twins:
        org = org_name(new_orgs, twin) or ""
        same = restore.attachments(twin, out) == [("codes.txt", ORG_TWINS[org])]
        assert same, f"{org}: not its own codes.txt"


def revisions(restore: Restore) -> dict[str, str]:
    restore.run("sync")
    return {i["id"]: i["revisionDate"] for i in restore.items()}


def test_a_second_run_changes_nothing_and_says_so(
    backup: Backup, restore: Restore, raw: dict, imported: dict, uploaded: int
):
    """docs/restore.md: run it again after a failure, it only adds what is missing."""
    before = revisions(restore)
    run = run_restore(backup, restore, *OPTIONS)
    assert run.problems() == []
    assert "  It holds what an earlier run imported. This run adds only what is missing." in (
        run.lines
    )
    assert "  0 of 3 exports, an earlier run imported the others" in run.lines
    assert run.numbers(UPLOADED) == [(0, uploaded)]
    assert run.numbers(SET) == [(0, org_items(raw))]
    assert revisions(restore) == before


def test_a_folder_name_the_account_lacks_leaves_the_item_in_its_folder(
    backup: Backup, restore: Restore, imported: dict
):
    [clients] = [f for f in restore.json("list", "folders") if f["name"] == CLIENTS]

    def rename(name: str) -> None:
        encoded = base64.b64encode(json.dumps({"name": name}).encode()).decode()
        restore.run("edit", "folder", clients["id"], encoded)

    before = revisions(restore)
    rename(f"{CLIENTS} renamed")
    try:
        run = run_restore(backup, restore, *OPTIONS)
    finally:
        rename(CLIENTS)
    in_folder = imported[backup.made["Org in folder"]]["id"]
    [line] = run.problems()
    assert NO_FOLDER in line
    assert backup.made["Org in folder"] in line and in_folder in line
    after = revisions(restore)
    assert after == before
    assert restore.json("get", "item", in_folder)["folderId"] == clients["id"]


def test_the_count_shows_as_many_items_and_attachments_as_the_backup(raw: dict, first_run: Run):
    """docs/restore.md: the two count lines show the same numbers."""
    attachments = sum(len(item.get("attachments") or []) for item in raw.values())
    numbers = f"{len(raw)} items, {attachments} attachments"
    assert f"  The account: {numbers}" in first_run.lines
    assert f"  The backup:  {numbers}" in first_run.lines
    assert "  They match" in first_run.lines


def test_the_restore_checks_an_unlocked_session_against_the_selected_account(
    backup: Backup, restore: Restore
):
    assert restore.cli.appdata is not None
    state = Path(restore.cli.appdata) / "data.json"
    before = state.read_bytes()
    run = run_restore(backup, restore, *OPTIONS, "--email", "other@example.test", code=1)
    assert "The unlocked session is for a different account or server." in run.stderr
    assert "Importing the exports" not in run.lines
    assert state.read_bytes() == before
    assert not list(backup.root.glob("bw-session.*"))


def test_a_full_account_makes_the_script_warn_and_stop(
    backup: Backup, restore: Restore, raw: dict, imported: dict
):
    """The backup unzipped again, without the progress of the runs above, into the account
    that holds them: the script says what it holds and imports nothing without a yes."""
    again = backup.root.parent / "again"
    shutil.copytree(backup.root, again, ignore=shutil.ignore_patterns("restore-progress.json"))
    personal = [i for i in raw.values() if not i.get("organizationId")]
    archived = [i for i in personal if i.get("archivedDate")]
    folders = [f for f in backup.json("raw/folders.json") if f["id"]]
    warning = (
        f"It is not empty: {len(personal)} items, {len(archived)} archived, 0 in the trash and "
        f"{len(folders)} folders. An import adds the backup next to them and replaces nothing."
    )
    before = revisions(restore)
    try:
        run = run_restore(backup, restore, *OPTIONS, where=again, code=1)
        assert run.problems() == [warning]
        assert run.stderr.startswith("No answer to: Import into it anyway?")
        assert "--yes" in run.stderr
        run = run_restore(backup, restore, *OPTIONS, where=again, stdin="no\n", code=1)
        assert run.problems() == [warning]
        assert run.stderr.startswith("Nothing was imported.")
    finally:
        shutil.rmtree(again)
    assert revisions(restore) == before


def test_on_a_file_system_that_ignores_case_the_case_twins_come_from_backup_zip(
    backup: Backup, restore: Restore, imported: dict, uploaded: int
):
    """docs/restore.md, Unzip the backup: on Windows or macOS both names of the case twins
    open one file, which holds the bytes of the member unzipped last. Without backup.zip the
    script uploads neither of them, with it both with their own names and bytes."""
    item_id = backup.made["case twins"]
    target = imported[item_id]["id"]
    for attachment in restore.json("get", "item", target)["attachments"]:
        restore.run("delete", "attachment", attachment["id"], "--itemid", target)
    folder = backup.root / "item-attachments" / item_id
    [(first, _), (second, last)] = CASE_TWINS.items()
    archive = backup.root / "backup.zip"
    aside = backup.root.parent / "backup.zip"
    (folder / second).unlink()
    (folder / first).write_bytes(last)
    os.link(folder / first, folder / second)
    archive.rename(aside)
    try:
        run = run_restore(backup, restore, *OPTIONS)
        shared = [line for line in run.problems() if "shares its file" in line]
        assert len(shared) == len(CASE_TWINS), run.problems()
        restore.run("sync")
        assert not restore.json("get", "item", target).get("attachments")
        aside.rename(archive)
        run = run_restore(backup, restore, *OPTIONS)
        assert run.problems() == []
        assert run.numbers(UPLOADED) == [(len(CASE_TWINS), uploaded - len(CASE_TWINS))]
    finally:
        if aside.exists():
            aside.rename(archive)
        (folder / second).unlink()
        for name, content in CASE_TWINS.items():
            (folder / name).write_bytes(content)
    out = backup.root.parent / "folded"
    out.mkdir()
    restore.run("sync")
    restored = restore.json("get", "item", target)
    assert restore.attachments(restored, out) == sorted(CASE_TWINS.items())


def test_the_trash_imports_as_docs_restore_says(backup: Backup, restore: Restore, imported):
    """Runs last: it adds the trash items to the restore account, then their attachments.
    The trash import is done by a run that stops once bw is done, and the script goes on
    without importing it again."""
    trash = trashed(backup)
    assert {i["name"] for i in trash} == {
        "Old forum account",
        "Expired license key",
        "Binned",
        "Shelved and binned",
    }
    options = [option for option in OPTIONS if option != "--no-trash"]
    ## a run that bw leaves after the trash import is done, as when the connection drops
    script = script_module(backup)
    assert restore.cli.appdata is not None

    class Dropped(script.Bw):
        def run(self, *args: str) -> str:
            out = super().run(*args)
            if args[0] == "import":
                raise script.Stop("The connection was lost.")
            return out

    progress = script.Progress(str(backup.root), script.destination(restore.json("status")))
    dropped = Dropped([shutil.which("bw")], restore.cli.appdata, restore.key)
    with pytest.raises(script.Stop):
        script.import_trash(
            dropped, script.Backup(str(backup.root)), progress, SimpleNamespace(trash=True)
        )
    assert progress.pending["adds"] == len(trash)
    run = run_restore(backup, restore, *options, "--trash")
    assert run.problems() == []
    assert "  An earlier run stopped after the import of the trash, which is all there" in (
        run.lines
    )
    ## the attachments of the other items are there already, then those of the trash come
    first, then = run.numbers(UPLOADED)
    assert first[0] == 0
    assert then[0] == 2
    assert "  They match" in run.lines
    assert not (backup.root / "trash-import.json").exists()
    matching = match_backup(backup, restore, trash=True)
    assert not matching.unmatched
    out = backup.root.parent / "trash"
    out.mkdir()
    for item in trash:
        new = matching.pairs[item["id"]]
        ## what bw import refuses or would take over from a trashed item is dropped
        assert not [key for key in TRASH_DROPPED if key != "id" and new.get(key)], item["name"]
        diffs = differing(item, new)
        assert not diffs, f"{item['name']}: {diffs}"
        same = restore.attachments(new, out) == backup.attachments(item)
        assert same, f"{item['name']}: attachments differ"
        assert bool(new.get("archivedDate")) == bool(item.get("archivedDate")), item["name"]
    ## a second run with the trash adds nothing
    before = revisions(restore)
    again = run_restore(backup, restore, *options, "--trash")
    assert again.problems() == []
    assert "  Imported by an earlier run" in again.lines
    assert revisions(restore) == before


def test_a_restore_without_premium_counts_right_and_names_the_attachments_that_need_it(
    backup: Backup, restore: Restore, raw: dict
):
    """Runs after the others on the emptied account: the restore in an account without
    premium. bw then lists no archived item, so the script finds the archived note through
    bw's CLI state. bw refuses the attachments of personal items, and the script names each
    of them. The imports are done by hand, as the sync after an import would fetch the
    profile with premium again."""
    restore.empty()
    import_exports(backup, restore)
    restore.run("sync")
    appdata = restore.cli.appdata
    assert appdata is not None
    set_premium(False, appdata)
    try:
        listed = restore.json("list", "items", "--archived")
        assert not [i for i in listed if i.get("archivedDate")], "bw still lists archived items"
        run = run_restore(backup, restore, *OPTIONS)
        personal = sorted(
            a["id"]
            for item in raw.values()
            if not item.get("organizationId")
            for a in item.get("attachments") or []
        )
        org = sum(
            len(item.get("attachments") or [])
            for item in raw.values()
            if item.get("organizationId")
        )
        needs = [line for line in run.problems() if line.endswith(NEEDS_PREMIUM)]
        assert sorted(line.split()[1] for line in needs) == personal
        shelved = raw[backup.made["shelved"]]
        said = f"attachment {shelved['attachments'][0]['id']} of backup item {shelved['id']}"
        assert f"{said}{NEEDS_PREMIUM}" in run.problems()
        assert run.numbers(UPLOADED) == [(org, 0)]
        assert run.numbers(SET) == [(2, org_items(raw) - 2)]
        others = [line for line in run.problems() if not line.endswith(NEEDS_PREMIUM)]
        assert all(line.startswith("They differ.") for line in others), others
        ## the run changed the vault, so its last sync fetched the profile with premium again
        restore.run("sync")
        set_premium(False, appdata)
        again = run_restore(backup, restore, *OPTIONS)
        assert [line for line in again.problems() if line.endswith(NEEDS_PREMIUM)] == needs
        assert again.numbers(UPLOADED) == [(0, org)]
        attachments = sum(len(item.get("attachments") or []) for item in raw.values())
        assert f"  The account: {len(raw)} items, {org} attachments" in again.lines
        assert f"  The backup:  {len(raw)} items, {attachments} attachments" in again.lines
    finally:
        set_premium(True, appdata)
