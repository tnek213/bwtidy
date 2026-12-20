"""docs/restore.py, the restore script of every backup, and a fake bw to run it against.

The script needs only a stock python3 (3.8 or later, the standard library alone) and bw.
tests/repo/test_restore_doc.py and test_restore_doc_without_premium.py run it on a small
unzipped backup with the fake bw below on the PATH. What it does against a real account is
test_backup_import.py's.
"""

import base64
import importlib.util
import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "docs" / "restore.py"
## the session key the fake account takes, never one of a real vault
SESSION = "fake-session-key-0123456789"

## the fake bw keeps the account in the JSON file of FAKE_BW and logs each call beside it.
## It needs BW_SESSION for what a locked bw refuses, and premium for a personal attachment.
FAKE_BW = """#!{python}
import base64, json, os, sys
path = os.environ["FAKE_BW"]
with open(path, encoding="utf-8") as file:
    vault = json.load(file)
args = [a for a in sys.argv[1:] if a != "--nointeraction"]
with open(path + ".calls", "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
with open(path + ".appdata", "a", encoding="utf-8") as log:
    log.write(os.environ["BITWARDENCLI_APPDATA_DIR"] + "\\n")
store = vault["store"]


def save():
    with open(path, "w", encoding="utf-8") as file:
        json.dump(vault, file)


def out(value):
    print(json.dumps(value))


def fail(message):
    sys.stderr.write(message + "\\n")
    sys.exit(1)


def by_id(item_id):
    return next(i for i in store if i["id"] == item_id)


active = [i for i in store if not i.get("deletedDate")]
locked = ("sync", "list", "get", "import", "create", "edit")
command = args[1] if args[0] == "--raw" else args[0]
if command in locked and os.environ.get("BW_SESSION") != vault["session"]:
    fail("Vault is locked.")
if args == ["--version"]:
    print(vault.get("version", "2026.11.1"))
elif args[0] == "status":
    out({{"status": vault["status"], "serverUrl": vault.get("server"),
          "userEmail": vault.get("email"), "userId": vault.get("user_id")}})
elif args[0] == "sync":
    if vault.get("sync_error"):
        fail(vault["sync_error"])
    print("Syncing complete.")
elif args[0] == "config":
    vault["server"] = args[2]
    save()
elif args[0] == "logout":
    vault["status"] = "unauthenticated"
    save()
elif args[0] in ("login", "unlock"):
    sys.stderr.write("? Master password: [input is hidden]\\n")
    if vault.get("login_error"):
        fail(vault["login_error"])
    if args[0] == "login":
        vault["email"] = args[1]
    vault["status"] = "unlocked"
    save()
    print(vault["session"])
elif args[:2] == ["list", "items"]:
    if "--trash" in args:
        out([i for i in store if i.get("deletedDate")])
    elif "--archived" in args:
        # without premium bw lists the items that are not archived in place of the archived ones
        out([i for i in active if bool(i.get("archivedDate")) == vault["premium"]])
    else:
        out([i for i in active if not i.get("archivedDate")])
elif args[0] == "list":
    out(vault.get(args[1], []))
elif args[:2] == ["get", "item"]:
    out(by_id(args[2]))
elif args[:3] == ["--raw", "get", "attachment"]:
    if vault.get("download_error"):
        fail(vault["download_error"])
    item = by_id(args[args.index("--itemid") + 1])
    content = vault["files"][item["id"] + "/" + args[3]]
    sys.stdout.buffer.write(base64.b64decode(content))
elif args[0] == "import":
    with open(args[2], encoding="utf-8") as file:
        data = json.load(file)
    org = args[args.index("--organizationid") + 1] if "--organizationid" in args else None
    # how each import ends, in the order of the imports: ok, or failing before, after or
    # halfway through what it adds
    endings = vault.get("import_endings") or []
    ending = endings.pop(0) if endings else "ok"
    items = data.get("items", [])
    if ending == "before":
        items = []
    elif ending == "halfway":
        items = items[: len(items) // 2]
    for item in items:
        new = {{k: v for k, v in item.items() if k not in ("id", "attachments")}}
        new["id"] = "new-%d" % len(store)
        if org:
            new["organizationId"] = org
        store.append(new)
    save()
    if ending != "ok":
        fail("The connection was lost.")
elif args[:2] == ["create", "attachment"]:
    item = by_id(args[args.index("--itemid") + 1])
    file_name = os.path.basename(args[args.index("--file") + 1])
    if vault.get("upload_error"):
        fail(vault["upload_error"])
    if not vault["premium"] and not item.get("organizationId"):
        fail("Premium status is required to use this feature.")
    attachments = item.setdefault("attachments", [])
    attachment_id = "new-att-%d" % len(attachments)
    attachments.append({{"id": attachment_id, "fileName": file_name}})
    with open(args[args.index("--file") + 1], "rb") as file:
        content = base64.b64encode(file.read()).decode()
    vault.setdefault("files", {{}})[item["id"] + "/" + attachment_id] = content
    save()
    out(item)
elif args[:2] == ["edit", "item"]:
    edited = json.loads(base64.b64decode(sys.stdin.read()))
    store[store.index(by_id(args[2]))] = edited
    save()
    out(edited)
else:
    fail("unknown command " + " ".join(args))
"""

Item = dict[str, Any]


def load_script() -> ModuleType:
    """docs/restore.py as a module, without running its main."""
    spec = importlib.util.spec_from_file_location("restore_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_backup(
    directory: Path,
    items: list[Item],
    archived: list[Item] | None = None,
    trash: list[Item] | None = None,
    files: dict[str, bytes] | None = None,
) -> None:
    """An unzipped backup with restore.py in directory, its personal export holding items.

    files are the attachment files by their path below item-attachments.
    """
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "restore.py").write_text(SCRIPT.read_text())
    raw = directory / "raw"
    raw.mkdir()
    listings = {"items": items, "archived": archived or [], "trash": trash or []}
    for name in ("folders", "collections", "organizations"):
        listings[name] = []
    for name, listing in listings.items():
        (raw / f"{name}.json").write_text(json.dumps(listing))
    export = {"encrypted": False, "folders": [], "items": items + (archived or [])}
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as personal:
        personal.writestr("data.json", json.dumps(export))
    (directory / "personal-export.zip").write_bytes(data.getvalue())
    for path, content in (files or {}).items():
        target = directory / "item-attachments" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


class FakeAccount:
    """The account of the fake bw, in tmp: its items, premium and status."""

    def __init__(self, tmp: Path, store: list[Item], premium: bool = True) -> None:
        self.path = tmp / "vault.json"
        self.bin = tmp / "bin"
        self.bin.mkdir()
        fake = self.bin / "bw"
        fake.write_text(FAKE_BW.format(python=sys.executable))
        fake.chmod(0o755)
        self.appdata = tmp / "appdata"
        self.appdata.mkdir()
        self.save({"store": store, "premium": premium, "status": "unlocked", "session": SESSION})

    def load(self) -> dict[str, Any]:
        return json.loads(self.path.read_text())

    def save(self, vault: dict[str, Any]) -> None:
        self.path.write_text(json.dumps(vault))

    def set(self, **values: Any) -> None:
        self.save({**self.load(), **values})

    def items(self) -> list[Item]:
        return self.load()["store"]

    def files(self, item: Item) -> list[tuple[str, bytes]]:
        """File name and uploaded bytes of every attachment of an item of the account."""
        files = self.load().get("files", {})
        return sorted(
            (a["fileName"], base64.b64decode(files[f"{item['id']}/{a['id']}"]))
            for a in item.get("attachments") or []
        )

    def calls(self) -> list[list[str]]:
        log = Path(f"{self.path}.calls")
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def env(self, session: bool = True) -> dict[str, str]:
        """The environment of a run: the fake bw first on the PATH, and with session its
        unlocked session as the tests of test_backup_import.py hand it over."""
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("BW_SESSION", "BITWARDENCLI_APPDATA_DIR")
        }
        env.update(PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}", FAKE_BW=str(self.path))
        if session:
            env.update(BW_SESSION=SESSION, BITWARDENCLI_APPDATA_DIR=str(self.appdata))
        return env


## the options that answer every question of a run that goes through
QUIET = ["--no-trash", "--hide-legacy-passwords", "--no-logout", "--keep-files"]


def run_script(
    directory: Path,
    account: FakeAccount,
    *args: str,
    stdin: str | None = None,
    session: bool = True,
    python: str = sys.executable,
) -> subprocess.CompletedProcess[str]:
    """Run the restore.py of directory there, with stdin as its input (none without)."""
    return subprocess.run(
        [python, "restore.py", *args],
        cwd=directory,
        env=account.env(session),
        input=stdin,
        stdin=subprocess.DEVNULL if stdin is None else None,
        capture_output=True,
        text=True,
        timeout=60,
    )


def problems(done: subprocess.CompletedProcess[str]) -> list[str]:
    """The lines the script marks as a problem, without the mark."""
    return [line[4:] for line in done.stdout.splitlines() if line.startswith("  ! ")]
