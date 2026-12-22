"""Restore a vault from a bwtidy backup into an empty Bitwarden or Vaultwarden account.

Run it from the directory you unzipped the backup into, with Python 3.8 or later:

    python3 restore.py      (Linux and macOS)
    py restore.py           (Windows)

It checks that the Bitwarden CLI (bw) is installed and logs in to the account you restore
into. It checks that the account and its organizations are empty, imports the personal export
and each organization export, puts back the folders and favorites of organization items and
uploads the attachments. It can bring back the trash. Then it counts the account against the
backup and offers to log bw out and to delete the decrypted files.

It asks its questions as it goes. Every question also has an option, which
`python3 restore.py --help` lists. A second run adds only what is missing. RESTORE.md beside
this script says more. The script uses only Python's standard library.
"""

import argparse
import base64
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from collections import Counter
from contextlib import ExitStack

WRITTEN_FOR = "Written for bwtidy COMMIT."
MIN_PYTHON = (3, 8)
# the version of the Bitwarden CLI that bwtidy uses (scripts/update-deps writes it)
CLI_VERSION = "2026.11.2"
DEFAULT_SERVER = "https://vault.bitwarden.com"
# the restore keeps bw's state in the restore directory, apart from any other CLI state
CLI_STATE = "bw-state"
PROGRESS = "restore-progress.json"
UPLOAD = "upload"
# the decrypted backup as docs/restore.md names it, kept in the restore directory
ARCHIVE = "backup.zip"
# characters Windows does not allow in a file name, besides the control characters
NOT_ON_WINDOWS = '<>:"/\\|?*'
# names Windows keeps for devices, with any extension
DEVICES = {"CON", "PRN", "AUX", "NUL"} | {p + str(n) for p in ("COM", "LPT") for n in range(1, 10)}
# what Python's zipfile writes in place of each of these characters on Windows
WINDOWS_UNZIP = str.maketrans(':<>|"?*', "_______")
# what bw answers for an attachment of a personal item when the account has no premium
PREMIUM = b"Premium status is required"
AUTH_PROMPTS = (
    "Master password:",
    "Two-step login code:",
    "New device verification required. Enter OTP sent to login email:",
)
METHOD_PROMPT = "Two-step login method:"
AUTH_METHODS = ("Authenticator App", "Email", "Yubico OTP Security Key", "Cancel")
TERMINAL_ESCAPE = re.compile(rb"\x1b\[[0-?]*[ -/]*[@-~]")
# what an import makes anew, and what the key compares by name instead
LEFT_OUT = {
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
# what bw import refuses or would take over from an item of the trash
TRASH_DROPPED = ("deletedDate", "folderId", "organizationId", "collectionIds")
# the fields that earlier versions of bwtidy kept in the bwtidy note
LEGACY_FIELDS = ("backup-password", "older-backup-passwords")
NO_STATE = (
    "bw lists archived items only for an account with premium. Without premium this script "
    "finds them by id in bw's CLI state, which is not in BITWARDENCLI_APPDATA_DIR. Unset "
    "BW_SESSION and BITWARDENCLI_APPDATA_DIR and run the script again, so it keeps bw's "
    "state in the restore directory."
)
UNREADABLE = (
    "bw's CLI state is in BITWARDENCLI_APPDATA_DIR but holds no item list this script can "
    "read. Without premium bw lists no archived item and the script finds them by id only in "
    "that list. Install bw " + CLI_VERSION + " or give the account premium, then run the "
    "script again."
)
NPM = "npm install -g @bitwarden/cli@" + CLI_VERSION
DOWNLOAD = "https://bitwarden.com/download/?app=cli&platform="
# how to get each command line tool the script runs, by system
HINTS = {
    "bw": {
        "linux": [
            "Install it with `" + NPM + "` or `sudo snap install bw`,",
            "or take the build from " + DOWNLOAD + "linux and put it on your PATH.",
        ],
        "macos": [
            "Install it with `" + NPM + "`,",
            "or take the build from " + DOWNLOAD + "macos and put it on your PATH.",
        ],
        "windows": [
            "Install it with `" + NPM + "` or `choco install bitwarden-cli`,",
            "or take bw.exe from " + DOWNLOAD + "windows and put it on your PATH.",
        ],
        "other": [
            "Install it with `" + NPM + "`,",
            "or take a build from https://bitwarden.com/download/ and put it on your PATH.",
        ],
    },
}


class Stop(Exception):
    """The restore cannot go on. The message says why and what to do next."""


def main(argv=None):
    """The steps of the restore, in their order. Returns the exit code."""
    if sys.version_info < MIN_PYTHON:
        print("The restore needs Python 3.8 or later, this is " + platform.python_version())
        print("Get a newer one from https://www.python.org/downloads/ and run it again.")
        return 1
    options = parse_options(argv)
    directory = os.path.dirname(os.path.abspath(__file__))
    try:
        print("The bwtidy restore script. " + WRITTEN_FOR)
        command = check_tools(directory)
        backup = read_backup(directory)
        with ExitStack() as temporary_state:
            bw = log_in(command, directory, options, temporary_state)
            progress = Progress(directory, destination(bw.status()))
            check_account(bw, progress, options)
            orgs = check_organizations(bw, backup, progress, options)
            import_exports(bw, backup, orgs, progress)
            trash = progress.done("trash")
            restore_items(bw, backup, orgs, trash)
            if import_trash(bw, backup, progress, options):
                trash = True
                restore_items(bw, backup, orgs, trash)
            count(bw, backup, orgs, trash)
            show_legacy_passwords(backup, options)
            clean_up(bw, directory, options)
    except Stop as stop:
        sys.stdout.flush()
        print(str(stop), file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError, zipfile.BadZipFile):
        sys.stdout.flush()
        print(
            "The restore could not read or write its files or CLI data. "
            "Check that the backup is fully extracted and the directory is writable.",
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Run the script again to go on, it adds only what is missing.")
        return 130
    return 0


class RestoreArguments(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid restore options. Run restore.py --help for usage.\n")


def parse_options(argv):
    parser = RestoreArguments(
        prog="restore.py",
        description="Restore a vault from the bwtidy backup in this directory. Every option "
        "answers one of the questions the script asks otherwise.",
    )
    parser.add_argument("--server", help="the URL of your server (" + DEFAULT_SERVER + ")")
    parser.add_argument("--email", help="the email of the account to restore into")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="import also when the account or an organization is not empty",
    )
    parser.add_argument(
        "--skip-missing-organizations",
        action="store_true",
        help="leave out each organization of the backup that the account lacks",
    )
    # each question that has an answer either way, by the name of its answer
    switches = (
        ("trash", "--trash", "bring back the trash", "--no-trash", "leave the trash out"),
        (
            "legacy_passwords",
            "--show-legacy-passwords",
            "show the password fields of an earlier bwtidy version",
            "--hide-legacy-passwords",
            "do not show them",
        ),
        ("logout", "--logout", "log bw out at the end", "--no-logout", "leave bw logged in"),
        (
            "keep_files",
            "--keep-files",
            "keep the restore directory",
            "--delete-files",
            "delete the restore directory at the end",
        ),
    )
    for dest, yes, yes_help, no, no_help in switches:
        group = parser.add_mutually_exclusive_group()
        group.add_argument(yes, dest=dest, action="store_true", help=yes_help)
        group.add_argument(no, dest=dest, action="store_false", help=no_help)
        parser.set_defaults(**{dest: None})
    return parser.parse_args(argv)


# --- output and questions


def step(text):
    print(text, flush=True)


def result(text):
    print("  " + text, flush=True)


def problem(text):
    print("  ! " + text, flush=True)


def ask(question, option):
    """The reader's answer, or a Stop when stdin has none (the option answers it instead)."""
    try:
        return input("  " + question + " ").strip()
    except EOFError:
        raise Stop(
            "No answer to: " + question + " Answer it at a terminal or run the script "
            "with " + option + "."
        ) from None


def yes_or_no(question, option):
    while True:
        answer = ask(question + " [y/n]", option).lower()
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False


def system():
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform in ("win32", "cygwin"):
        return "windows"
    return "other"


# --- bw


class Bw:
    """Run bw with the restore's CLI state and, once unlocked, the session key."""

    def __init__(self, command, appdata, session=None):
        self.command = command
        self.appdata = appdata
        self.session = session

    def env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("BW_")}
        env["BITWARDENCLI_APPDATA_DIR"] = self.appdata
        if self.session:
            env["BW_SESSION"] = self.session
        return env

    def call(self, args, data, stdout):
        try:
            return subprocess.run(
                [*self.command, *args, "--nointeraction"],
                env=self.env(),
                input=data or b"",
                stdout=stdout,
                stderr=subprocess.PIPE,
            )
        except OSError:
            raise Stop(
                "bw could not start. Check its installation and run the script again."
            ) from None

    def run(self, *args):
        """Return bw's output for internal use."""
        done = self.call(args, None, subprocess.PIPE)
        if done.returncode != 0:
            raise Stop("bw " + args[0] + " failed. Check your connection and account permissions.")
        return done.stdout.decode("utf-8", "replace")

    def json(self, *args):
        try:
            return json.loads(self.run(*args))
        except ValueError:
            raise Stop("bw " + args[0] + " returned unreadable data. Check its version.") from None

    def tried(self, *args, data=None):
        """Return a fixed result code for an edit or upload."""
        done = self.call(args, data, subprocess.DEVNULL)
        if done.returncode == 0:
            return "ok"
        if args[:2] == ("create", "attachment") and PREMIUM in done.stderr:
            return "premium"
        return "failed"

    def attachment_digest(self, attachment_id, item_id, directory):
        """Hash an attachment downloaded into the restore directory, or None on failure."""
        args = ("--raw", "get", "attachment", attachment_id, "--itemid", item_id)
        with tempfile.TemporaryFile(dir=directory) as file:
            if self.call(args, None, file).returncode != 0:
                return None
            file.seek(0)
            return file_digest(file)

    def interactive(self, *args):
        """Keep bw's terminal input and display only known authentication prompts."""
        try:
            with subprocess.Popen(
                [*self.command, *args, "--raw"],
                env=self.env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as process:
                assert process.stdout is not None and process.stderr is not None
                prompts = threading.Thread(target=relay_prompts, args=(process.stderr,))
                prompts.start()
                try:
                    key = process.stdout.read().decode("utf-8", "replace").strip()
                    code = process.wait()
                finally:
                    if process.poll() is None:
                        process.terminate()
                    prompts.join()
        except OSError:
            raise Stop(
                "bw could not start. Check its installation and run the script again."
            ) from None
        if code != 0 or not key:
            raise Stop(
                "bw " + args[0] + " did not succeed. Check the email, the master "
                "password and the code, then run the script again."
            )
        return key

    def status(self):
        return self.json("status")


def relay_prompts(pipe):
    # Inquirer redraws prompts without a newline and can split them across writes.
    recent = b""
    last = None
    while True:
        chunk = pipe.read1(4096)
        if not chunk:
            return
        recent = (recent + chunk)[-8192:]
        screen = TERMINAL_ESCAPE.sub(b"", recent).decode("utf-8", "replace")
        markers = ("? " + prompt for prompt in (*AUTH_PROMPTS, METHOD_PROMPT))
        position, marker = max((screen.rfind(marker), marker) for marker in markers)
        if position < 0:
            continue
        prompt = marker[2:]
        if prompt == METHOD_PROMPT:
            menu = screen[position + len(marker) :]
            selected = {
                line[2:].strip() for line in menu.splitlines() if line.startswith(("❯ ", "> "))
            }
            for method in AUTH_METHODS:
                if method in selected and method != last:
                    print(
                        "Use the arrow keys and Enter. Selected: " + method,
                        file=sys.stderr,
                        flush=True,
                    )
                    last = method
                    break
        elif prompt != last:
            print(prompt, file=sys.stderr, flush=True)
            last = prompt


def cli_state(appdata):
    """bw's CLI state, None when there is none and {} when it is no JSON object."""
    path = os.path.join(appdata, "data.json") if appdata else ""
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as file:
            state = json.load(file)
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def state_ciphers(state):
    """Every cipher of the CLI state by its id, None without its ciphers."""
    # None also when bw keeps its ciphers under a key this script does not know
    found = None
    for key, ciphers in state.items():
        if not key.endswith("_ciphers") or not isinstance(ciphers, dict):
            continue
        if found is None:
            found = {}
        for cipher_id, cipher in ciphers.items():
            if isinstance(cipher, dict):
                found[cipher.get("id") or cipher_id] = cipher
    return found


def archived_ids(state):
    """The ids of the archived items outside the trash in the state, None without its ciphers."""
    ciphers = state_ciphers(state)
    if ciphers is None:
        return None
    return [i for i, c in ciphers.items() if c.get("archivedDate") and not c.get("deletedDate")]


def has_premium(state):
    """Whether the premium flags bw goes by give the account premium, None without them."""
    for key, profile in state.items():
        if key.endswith("_billing_accountProfile") and isinstance(profile, dict):
            return bool(
                profile.get("hasPremiumPersonally") or profile.get("hasPremiumFromAnyOrganization")
            )
    return None


def account_items(bw):
    """Every item of the account outside the trash, the archived ones too."""
    items = bw.json("list", "items")
    # without premium bw lists the items that are not archived in place of the archived ones
    listed = bw.json("list", "items", "--archived")
    archived = [item for item in listed if item.get("archivedDate")]
    state = cli_state(bw.appdata)
    ids = None if state is None else archived_ids(state)
    if ids is not None:
        known = {item["id"] for item in items + archived}
        # bw gets an archived item by its id also without premium
        return items + archived + [bw.json("get", "item", i) for i in ids if i not in known]
    premium = None if state is None else has_premium(state)
    if premium is None:
        # without premium both listings are the same, so two empty ones tell nothing
        premium = (bool(listed) and len(archived) == len(listed)) or (bool(items) and not listed)
    if not premium:
        raise Stop(NO_STATE if state is None else UNREADABLE)
    return items + archived


# --- the backup


def load(path):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def not_trashed(items):
    return [item for item in items if not item.get("deletedDate")]


def attachment_count(items):
    return sum(len(item.get("attachments") or []) for item in items)


class Backup:
    """The unzipped backup: its listings and where its files are."""

    def __init__(self, directory):
        self.directory = directory
        raw = os.path.join(directory, "raw")
        self.items = load(os.path.join(raw, "items.json"))
        self.trash = load(os.path.join(raw, "trash.json"))
        self.archived = load(os.path.join(raw, "archived.json"))
        self.folders = load(os.path.join(raw, "folders.json"))
        self.collections = load(os.path.join(raw, "collections.json"))
        self.organizations = load(os.path.join(raw, "organizations.json"))

    def path(self, *parts):
        return os.path.join(self.directory, *parts)

    def active(self):
        """The items the exports bring back: the active ones, archived or not."""
        return self.items + not_trashed(self.archived)

    def trashed(self):
        """The items of the trash, the archived ones too."""
        return self.trash + [item for item in self.archived if item.get("deletedDate")]

    def moved(self):
        """The items of the trash as the trash import brings them back, with their old ids."""
        return [{k: v for k, v in i.items() if k not in TRASH_DROPPED} for i in self.trashed()]

    def restored(self, skipped, trash):
        """The backup items the restore brings back, those of skipped organizations left out."""
        items = self.active() + (self.moved() if trash else [])
        return [item for item in items if item.get("organizationId") not in skipped]

    def legacy_notes(self):
        """Each personal secure note with password fields of an earlier version, with them."""
        found = []
        for item in self.items + self.archived:
            if item.get("type") != 2 or item.get("organizationId"):
                continue
            fields = [f for f in item.get("fields") or [] if f.get("name") in LEGACY_FIELDS]
            if fields:
                found.append((item.get("name"), fields))
        return found


class Names:
    """Folder, collection and organization names by id, of the backup or of the account."""

    def __init__(self, folders, collections, organizations):
        self.folders = names(folders)
        self.collections = names(collections)
        self.organizations = names(organizations)

    def place(self, item):
        org = item.get("organizationId")
        return [
            item.get("type"),
            item.get("name"),
            (self.organizations.get(org) or "id " + org) if org else None,
        ]

    def key(self, item):
        # an organization export holds neither the folder nor the favorite flag
        personal = not item.get("organizationId")
        folder = item.get("folderId") if personal else None
        content = {
            k: v for k, v in item.items() if k not in LEFT_OUT and (personal or k != "favorite")
        }
        return json.dumps(
            self.place(item)
            + [
                self.folders.get(folder) if folder else None,
                sorted(
                    json.dumps(self.collections.get(c)) for c in item.get("collectionIds") or []
                ),
                sorted(json.dumps(leaf) for leaf in leaves(content)),
            ]
        )


def names(listing):
    return {entry["id"]: entry["name"] for entry in listing if entry.get("id")}


def leaves(value, path=()):
    """Every value below value that is neither an object nor an array, with its path."""
    if isinstance(value, dict):
        for key, child in value.items():
            yield from leaves(child, path + (key,))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from leaves(child, path + (index,))
    elif value is not None:
        yield [path, value]


def members(item):
    """Each attachment's id, file name and file in item-attachments/<item id>/."""
    used = set()
    for attachment in item.get("attachments") or []:
        member = attachment["fileName"]
        while member in used:
            member = attachment["id"] + "-" + member
        used.add(member)
        yield attachment["id"], attachment["fileName"], member


def same_names(listing):
    """The names that more than one entry of the listing has."""
    seen = [entry["name"] for entry in listing]
    return sorted({name for name in seen if seen.count(name) > 1})


class Progress:
    """What earlier runs imported, so a second run adds only what is missing.

    pending is the import that started and has not been marked done: what it imports, the
    owner it imports into (None for the personal vault), how many items the owner held before
    and how many it adds. A run that stops during an import leaves it for the next run.
    """

    def __init__(self, directory, account):
        self.path = os.path.join(directory, PROGRESS)
        self.account = account
        self.imported = []
        self.pending = None
        if os.path.isfile(self.path):
            saved = load(self.path)
            started = saved.get("imported") or saved.get("pending")
            if started and saved.get("account") != self.account:
                raise Stop(
                    "This directory has restore progress for a different account. "
                    "Unzip the backup into a new directory to restore to this account."
                )
            self.imported = saved.get("imported", [])
            self.pending = saved.get("pending")

    def started(self):
        """Whether an earlier run imported something or began to."""
        return bool(self.imported or self.pending)

    def done(self, what):
        return what in self.imported

    def interrupted(self, what):
        return bool(self.pending) and self.pending["what"] == what

    def start(self, what, owner, before, adds):
        self.pending = {"what": what, "owner": owner, "before": before, "adds": adds}
        self.save()

    def mark(self, what):
        self.imported.append(what)
        self.pending = None
        self.save()

    def clear(self):
        self.pending = None
        self.save()

    def reset(self):
        self.imported = []
        self.pending = None
        self.save()

    def save(self):
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=os.path.dirname(self.path), delete=False
        ) as file:
            path = file.name
            saved = {"account": self.account, "imported": self.imported}
            if self.pending:
                saved["pending"] = self.pending
            json.dump(saved, file)
        try:
            os.replace(path, self.path)
        finally:
            if os.path.exists(path):
                os.remove(path)


# --- the steps


def check_tools(directory):
    """The command that starts bw. Stops with a hint for each tool that is missing."""
    step("Checking Python and the Bitwarden CLI")
    found = {tool: shutil.which(tool) for tool in HINTS}
    missing = [tool for tool, path in found.items() if path is None]
    for tool in missing:
        problem(tool + " (the Bitwarden CLI) is not on your PATH.")
        for line in HINTS[tool][system()]:
            result("  " + line)
    if missing:
        raise Stop("Install what is missing and run the script again.")
    # the full path finds bw.cmd of an npm install on Windows too
    command = bw_command(str(found["bw"]))
    # bw starts with its state even for its version, so it gets the restore's own
    version = Bw(command, local_state(directory)).run("--version").strip()
    found_version = "bw " + CLI_VERSION if version == CLI_VERSION else "bw is available"
    result("Python " + platform.python_version() + ", " + found_version)
    return command


def bw_command(path):
    """The command that starts bw at path, Node.js with the script of an npm install for a
    batch file on Windows."""
    # Windows runs a batch file through cmd.exe, which reads & and % in the arguments
    if system() != "windows" or not path.lower().endswith((".cmd", ".bat")):
        return [path]
    folder = os.path.dirname(path)
    script = os.path.join(folder, "node_modules", "@bitwarden", "cli", "build", "bw.js")
    node = os.path.join(folder, "node.exe")
    if not os.path.isfile(node):
        node = shutil.which("node") or ""
    if os.path.isfile(script) and node.lower().endswith(".exe"):
        return [node, script]
    raise Stop(
        "bw on your PATH is a batch file the script cannot start safely. Install bw with `"
        + NPM
        + "` or take bw.exe from "
        + DOWNLOAD
        + "windows and put it first on your PATH."
    )


def read_backup(directory):
    step("Reading the backup")
    if not os.path.isfile(os.path.join(directory, "raw", "items.json")):
        raise Stop(
            "This directory holds no unzipped backup, raw/items.json is missing. Put "
            "restore.py in the directory you unzipped the backup into and run it there."
        )
    backup = Backup(directory)
    duplicates = same_names(backup.organizations)
    if duplicates:
        raise Stop(
            "The backup has organizations of the same name. Give each a name of its own "
            "in the account and in raw/organizations.json, then run the script again."
        )
    active = backup.active()
    result(
        f"{len(active)} items ({len(not_trashed(backup.archived))} archived), "
        f"{attachment_count(active)} attachments, {len(backup.trashed())} in the trash, "
        f"{len(backup.organizations)} organizations"
    )
    if backup.legacy_notes():
        result(
            "It holds password fields of an earlier bwtidy version ("
            + ", ".join(LEGACY_FIELDS)
            + "). They may open older backups. The script offers to show them at the end."
        )
    return backup


def local_state(directory):
    appdata = os.path.join(directory, CLI_STATE)
    if os.path.islink(appdata) or os.path.islink(os.path.join(appdata, "data.json")):
        raise Stop(
            "Move the linked bw-state out of the restore directory and run the script again."
        )
    return appdata


def destination(status):
    return {
        "server": (status.get("serverUrl") or DEFAULT_SERVER).rstrip("/"),
        "email": (status.get("userEmail") or "").lower(),
        "id": status.get("userId"),
    }


def matches_destination(status, server, email):
    account = destination(status)
    found_server, found_email = account["server"], account["email"]
    return (not server or server.rstrip("/") == found_server) and (
        not email or email.lower() == found_email
    )


def log_in(command, directory, options, temporary_state):
    """bw unlocked in the account to restore into."""
    step("Logging in")
    appdata = os.environ.get("BITWARDENCLI_APPDATA_DIR")
    session = os.environ.get("BW_SESSION")
    if appdata and session:
        local = local_state(directory)
        if os.path.realpath(appdata) != os.path.realpath(local):
            # bw opens its state for writing even when asked only for status.
            snapshot = temporary_state.enter_context(
                tempfile.TemporaryDirectory(prefix="bw-session.", dir=directory)
            )
            state_file = os.path.join(appdata, "data.json")
            if os.path.isfile(state_file):
                shutil.copyfile(state_file, os.path.join(snapshot, "data.json"))
            appdata = snapshot
        bw = Bw(command, appdata, session)
        status = bw.status()
        if status.get("status") == "unlocked":
            if not matches_destination(status, options.server, options.email):
                raise Stop(
                    "The unlocked session is for a different account or server. "
                    "Unset BW_SESSION and BITWARDENCLI_APPDATA_DIR and run the script again."
                )
            result("Using the unlocked session of BW_SESSION and BITWARDENCLI_APPDATA_DIR")
            return bw
        result("BW_SESSION did not unlock the vault. The script will log in.")
    bw = Bw(command, local_state(directory))
    os.makedirs(bw.appdata, exist_ok=True)
    status = bw.status()
    if status.get("status") != "unauthenticated":
        if matches_destination(status, options.server, options.email):
            result("bw is logged in from an earlier run. bw asks for the master password.")
            bw.session = bw.interactive("unlock")
            result("Unlocked")
            return bw
        bw.run("logout")
    server = options.server or ask("Server [" + DEFAULT_SERVER + "]:", "--server")
    email = options.email or ""
    while not email:
        email = ask("Email of the account to restore into:", "--email")
    server = server or DEFAULT_SERVER
    bw.run("config", "server", server)
    result("bw asks for the master password and any code the login needs.")
    bw.session = bw.interactive("login", email)
    status = bw.status()
    if status.get("status") != "unlocked" or not matches_destination(status, server, email):
        raise Stop("bw did not unlock the selected account. Check the server and email.")
    result("Logged in")
    return bw


def check_account(bw, progress, options):
    """Ask before importing into an account that holds something an earlier run did not add."""
    step("Checking that the account is empty")
    bw.run("sync")
    held = account_contents(bw)
    personal = held["items"] or held["trash"] or held["folders"]
    if not personal and not held["in organizations"]:
        if progress.started():
            progress.reset()
            result("It is empty, so the restore starts from the beginning")
        else:
            result("It is empty")
        return
    if progress.imported:
        result("It holds what an earlier run imported. This run adds only what is missing.")
        return
    # an earlier run that stopped during its first import was already allowed to import
    if progress.pending:
        result("An earlier run stopped during an import. This run checks whether it finished.")
        return
    if not personal:
        result("It is empty")
        return
    problem(
        f"It is not empty: {held['items']} items, {held['archived']} archived, "
        f"{held['trash']} in the trash and {held['folders']} folders. An import adds the backup "
        "next to them and replaces nothing."
    )
    if options.yes:
        result("Going on, as --yes says")
    elif not yes_or_no("Import into it anyway?", "--yes"):
        raise Stop(
            "Nothing was imported. Empty the account with Purge vault in the web vault "
            "or use a new account, then run the script again."
        )


def account_contents(bw):
    """How many personal items, archived items, items in the trash and folders bw shows, and
    how many items the organizations hold."""
    listed_items = bw.json("list", "items")
    items = [i for i in listed_items if not i.get("organizationId")]
    listed = bw.json("list", "items", "--archived")
    archived = {i["id"] for i in listed if i.get("archivedDate") and not i.get("organizationId")}
    trash = {i["id"] for i in bw.json("list", "items", "--trash") if not i.get("organizationId")}
    # bw lists archived items only for an account with premium, its CLI state holds them all
    state = cli_state(bw.appdata)
    ciphers = (state_ciphers(state) if state else None) or {}
    for cipher_id, cipher in ciphers.items():
        if cipher.get("organizationId"):
            continue
        if cipher.get("deletedDate"):
            trash.add(cipher_id)
        elif cipher.get("archivedDate"):
            archived.add(cipher_id)
    folders = [f for f in bw.json("list", "folders") if f.get("id")]
    return {
        "items": len(items) + len(archived),
        "archived": len(archived),
        "trash": len(trash),
        "folders": len(folders),
        "in organizations": len(listed_items) - len(items),
    }


class Organizations:
    """The account's organization of each organization of the backup, by the same name."""

    def __init__(self):
        self.by_backup_id = {}
        self.skipped = set()


def check_organizations(bw, backup, progress, options):
    step("Checking the organizations")
    orgs = Organizations()
    while True:
        account = bw.json("list", "organizations")
        if same_names(account):
            raise Stop(
                "The account has organizations of the same name. Give each a name of its "
                "own in the web vault and run the script again."
            )
        if not backup.organizations:
            result("The backup has none")
            return orgs
        by_name = {org["name"]: org["id"] for org in account}
        missing = [
            org
            for org in backup.organizations
            if org["name"] not in by_name and org["id"] not in orgs.skipped
        ]
        if not missing:
            break
        problem("The account has no organization named " + ", ".join(o["name"] for o in missing))
        result("Create each one in the web vault, or rename the one it became.")
        if options.skip_missing_organizations:
            answer = "skip"
        else:
            answer = ask(
                "Press Enter to check again, or type skip to leave them out:",
                "--skip-missing-organizations",
            )
        if answer.lower() == "skip":
            orgs.skipped.update(org["id"] for org in missing)
        else:
            bw.run("sync")
    for org in backup.organizations:
        if org["id"] not in orgs.skipped:
            orgs.by_backup_id[org["id"]] = by_name[org["name"]]
    check_organizations_empty(bw, backup, orgs, progress, options)
    result(
        f"{len(orgs.by_backup_id)} found, {len(orgs.skipped)} left out"
        if orgs.skipped
        else f"{len(orgs.by_backup_id)} found"
    )
    return orgs


def check_organizations_empty(bw, backup, orgs, progress, options):
    """Ask before importing into an organization that holds items an earlier run did not add."""
    held = {}
    listings = (("list", "items"), ("list", "items", "--archived"), ("list", "items", "--trash"))
    for listing in listings:
        for item in bw.json(*listing):
            if item.get("organizationId"):
                held.setdefault(item["organizationId"], set()).add(item["id"])
    state = cli_state(bw.appdata)
    for item_id, item in ((state_ciphers(state) if state else None) or {}).items():
        if item.get("organizationId"):
            held.setdefault(item["organizationId"], set()).add(item_id)
    full = [
        (org["name"], len(held.get(orgs.by_backup_id[org["id"]], ())))
        for org in backup.organizations
        if org["id"] in orgs.by_backup_id
        and held.get(orgs.by_backup_id[org["id"]])
        and not progress.done("org " + org["id"])
        and not progress.interrupted("org " + org["id"])
    ]
    if not full:
        return
    for name, items in full:
        problem(f"{name} is not empty, it holds {items} items.")
    result("An import adds the backup next to them and replaces nothing.")
    if options.yes:
        result("Going on, as --yes says")
    elif not yes_or_no("Import into them anyway?", "--yes"):
        raise Stop(
            "Nothing was imported. Empty those organizations in the web vault, then run "
            "the script again."
        )


def held(bw, owner):
    """How many items outside the trash the owner holds, None for the personal vault."""
    bw.run("sync")
    ids = {i["id"] for i in bw.json("list", "items") if i.get("organizationId") == owner}
    for item in bw.json("list", "items", "--archived"):
        if item.get("archivedDate") and item.get("organizationId") == owner:
            ids.add(item["id"])
    # bw lists archived items only for an account with premium, its CLI state holds them all
    state = cli_state(bw.appdata)
    for cipher_id, cipher in ((state_ciphers(state) if state else None) or {}).items():
        if cipher.get("organizationId") == owner and not cipher.get("deletedDate"):
            ids.add(cipher_id)
    return len(ids)


def imported_earlier(bw, progress, what, said):
    """Whether the import that an earlier run stopped during finished. Forgets one that did
    not start and stops when the count cannot tell."""
    if not progress.interrupted(what):
        return False
    pending = progress.pending
    now = held(bw, pending["owner"])
    if now == pending["before"] + pending["adds"]:
        progress.mark(what)
        result("An earlier run stopped after the import of " + said + ", which is all there")
        return True
    if now == pending["before"]:
        progress.clear()
        result("An earlier run stopped before the import of " + said + " added anything")
        return False
    owner = "the organization" if pending["owner"] else "the personal vault"
    raise Stop(
        "An earlier run stopped during the import of " + said + " and the script cannot tell "
        f"whether it finished. Before it {owner} held {pending['before']} items, the import "
        f"adds {pending['adds']} and now it holds {now}. In the web vault delete what the "
        f"import added until {pending['before']} items remain, then run the script again. "
        "To start over, empty the account with Purge vault and run the script again. "
        "RESTORE.md says more."
    )


def import_once(bw, progress, what, owner, path, *args):
    """Import the file at path and mark it done, with what it starts saved before bw runs."""
    with open(path, encoding="utf-8") as file:
        adds = len(json.load(file).get("items") or [])
    progress.start(what, owner, held(bw, owner), adds)
    bw.run("import", "bitwardenjson", path, *args)
    progress.mark(what)


def import_exports(bw, backup, orgs, progress):
    """The personal export, then each organization export into its organization."""
    step("Importing the exports")
    before = len(progress.imported)
    finished = 0
    if imported_earlier(bw, progress, "personal", "the personal export"):
        finished += 1
    elif not progress.done("personal"):
        with zipfile.ZipFile(backup.path("personal-export.zip")) as personal:
            personal.extract("data.json", backup.directory)
        import_once(bw, progress, "personal", None, backup.path("data.json"))
    for backup_id, account_id in orgs.by_backup_id.items():
        what = "org " + backup_id
        if imported_earlier(bw, progress, what, "the export of organization " + backup_id):
            finished += 1
            continue
        if progress.done(what):
            continue
        export = backup.path("org-" + backup_id + "-export.json")
        import_once(bw, progress, what, account_id, export, "--organizationid", account_id)
    imported = len(progress.imported) - before - finished
    wanted = 1 + len(orgs.by_backup_id)
    if imported == wanted:
        result(f"The personal export and {len(orgs.by_backup_id)} organization exports")
    else:
        result(f"{imported} of {wanted} exports, an earlier run imported the others")


def restore_items(bw, backup, orgs, trash):
    """Pair the backup items with the imported ones, then put back what the import leaves out."""
    step("Pairing the backup items with the imported items")
    old = [i for i in backup.restored(orgs.skipped, trash) if not i.get("deletedDate")]
    old_names = Names(backup.folders, backup.collections, backup.organizations)
    bw.run("sync")
    new = account_items(bw)
    account_orgs = bw.json("list", "organizations")
    new_names = Names(bw.json("list", "folders"), bw.json("list", "collections"), account_orgs)
    pairs = pair(old, new, old_names, new_names)
    result(f"{len(pairs)} of {len(old)} paired")
    unpaired = [item["id"] for item in old if item["id"] not in pairs]
    for item_id in unpaired:
        problem("backup item " + item_id + ": no imported item fits it")
    if unpaired:
        result(
            "No imported item has its content, and no single unused one its type, name and "
            "organization. Check that each organization has the name it had in the backup."
        )
    set_folders(bw, old, pairs, old_names, new_names)
    upload_attachments(bw, backup, old, pairs)


def pair(old, new, old_names, new_names):
    """Each backup item's id to its imported item."""
    # the same content: the first unused imported item with the same key
    pool = {}
    for item in new:
        pool.setdefault(new_names.key(item), []).append(item)
    pairs = {}
    used = set()
    for item in old:
        same = pool.get(old_names.key(item))
        if same:
            pairs[item["id"]] = same.pop(0)
            used.add(pairs[item["id"]]["id"])
    # else the one unused imported item of its type, name and organization
    for item in old:
        if item["id"] not in pairs:
            place = old_names.place(item)
            fits = [n for n in new if n["id"] not in used and new_names.place(n) == place]
            if len(fits) == 1:
                pairs[item["id"]] = fits[0]
                used.add(fits[0]["id"])
    return pairs


def set_folders(bw, old, pairs, old_names, new_names):
    """An organization item's folder and favorite flag by the backup, as the import sets neither."""
    step("Setting the folders and favorites of organization items")
    folder_ids = {}
    for folder_id, folder_name in new_names.folders.items():
        folder_ids.setdefault(folder_name, folder_id)
    changed = 0
    right = 0
    lacking = 0
    for item in old:
        target = pairs.get(item["id"])
        if target is None or not item.get("organizationId"):
            continue
        folder = item.get("folderId")
        wanted = {"folderId": None, "favorite": bool(item.get("favorite"))}
        if folder:
            wanted["folderId"] = folder_ids.get(old_names.folders.get(folder))
            if wanted["folderId"] is None:
                lacking += 1
                problem(
                    "organization item "
                    + target["id"]
                    + " (backup item "
                    + item["id"]
                    + ") stays in its folder: the account has no folder of the name it had"
                )
                wanted["folderId"] = target.get("folderId")
        if (
            target.get("folderId") == wanted["folderId"]
            and bool(target.get("favorite")) == (wanted["favorite"])
        ):
            right += 1
            continue
        edited = dict(bw.json("get", "item", target["id"]), **wanted)
        encoded = base64.b64encode(json.dumps(edited).encode("utf-8"))
        # bw reads the encoded item from stdin, as a long one exceeds the Windows command line
        if bw.tried("edit", "item", target["id"], data=encoded) == "ok":
            changed += 1
        else:
            problem("organization item " + target["id"] + ": bw could not edit it")
            result("Check your permissions and run the script again.")
    result(f"{changed} set, {right} already right")
    if lacking:
        result("Create the missing folders in the web vault and run the script again.")


def file_digest(file):
    """Hash an open binary file without keeping the whole file in memory."""
    digest = hashlib.sha256()
    for block in iter(lambda: file.read(64 * 1024), b""):
        digest.update(block)
    return digest.digest()


def attachment_digests(bw, directory, item_id, attachment_ids):
    """Count each content digest, or return None if an attachment could not be read."""
    found = Counter()
    for attachment_id in attachment_ids:
        digest = bw.attachment_digest(attachment_id, item_id, directory)
        if digest is None:
            return None
        found[digest] += 1
    return found


def upload_attachments(bw, backup, old, pairs):
    step("Uploading the attachments")
    uploaded = 0
    there_already = 0
    failed = 0
    premium = 0
    unpacked = 0
    foreign = 0
    archive = os.path.isfile(backup.path(ARCHIVE))
    for item in old:
        target = pairs.get(item["id"])
        there = {}
        for attachment in (target or {}).get("attachments") or []:
            there.setdefault(attachment["fileName"], []).append(attachment["id"])
        listed = list(members(item))
        counts = Counter(file_name for _, file_name, _ in listed)
        checked = {}
        names = [member for _, _, member in listed]
        shared = shared_files(backup, item["id"], names)
        renamed = renamed_on_windows(names)
        # unzipped on Windows, the file of such a name is missing or holds another's bytes
        mangled = os.name == "nt" or any(
            not os.path.isfile(inside(backup.path("item-attachments"), item["id"], name) or "")
            for name in renamed
        )
        for attachment, file_name, member in listed:
            said = "attachment " + attachment + " of backup item " + item["id"]
            source = inside(backup.path("item-attachments"), item["id"], member)
            staged = inside(backup.path(UPLOAD), attachment, file_name)
            from_archive = member in shared or (member in renamed and (archive or mangled))
            if target is None:
                failed += 1
                problem(said + ": no imported item fits it, not uploaded")
            elif counts[file_name] == 1 and file_name in there:
                there_already += 1
            elif os.name == "nt" and not windows_allows(file_name):
                failed += 1
                foreign += 1
                problem(said + ": Windows does not allow its file name, not uploaded")
            elif source is None or staged is None:
                failed += 1
                problem(said + ": its file name is no plain file name on this system, not uploaded")
            elif from_archive and not archive:
                failed += 1
                unpacked += 1
                if member in shared:
                    problem(said + ": shares its file with another attachment, not uploaded")
                else:
                    problem(said + ": its file name changes when unzipped, not uploaded")
            elif not from_archive and not os.path.isfile(source):
                failed += 1
                problem(said + ": no file in the backup, not uploaded")
            else:
                content = packed(backup, item["id"], member) if from_archive else None
                if file_name in there:
                    if file_name not in checked:
                        checked[file_name] = attachment_digests(
                            bw, backup.directory, target["id"], there[file_name]
                        )
                    digests = checked[file_name]
                    if digests is None:
                        failed += 1
                        problem(said + ": bw could not check the files of this name, not uploaded")
                        continue
                    if content is None:
                        with open(source, "rb") as file:
                            digest = file_digest(file)
                    else:
                        digest = hashlib.sha256(content).digest()
                    if digests[digest]:
                        digests[digest] -= 1
                        there_already += 1
                        continue
                outcome = upload(bw, source, staged, target["id"], content)
                if outcome == "ok":
                    uploaded += 1
                elif outcome == "premium":
                    premium += 1
                    problem(said + ": needs premium on a personal item, not uploaded")
                else:
                    failed += 1
                    problem(said + ": bw could not upload it")
    shutil.rmtree(backup.path(UPLOAD), ignore_errors=True)
    result(f"{uploaded} uploaded, {there_already} already there")
    if premium:
        result(
            "Bitwarden takes an attachment of a personal item only from an account with "
            "premium. Give the account premium and run the script again."
        )
    if unpacked:
        result(
            "Some attachments do not unzip under their own names here. Put " + ARCHIVE + " in "
            "the restore directory, the script reads them from it."
        )
    if foreign:
        result(
            "bw names an attachment after its file, and Windows does not allow these names. "
            "Copy the restore directory to Linux or macOS and run the script again there."
        )
    if failed:
        result("Run the script again once the cause is fixed, it uploads only what is missing.")


def upload(bw, source, staged, item_id, content=None):
    """Upload the file (or content, the bytes from backup.zip) under its original file name, the
    last part of staged."""
    # bw names an attachment after its file
    os.makedirs(os.path.dirname(staged), exist_ok=True)
    if content is None:
        shutil.copyfile(source, staged)
    else:
        with open(staged, "wb") as file:
            file.write(content)
    return bw.tried("create", "attachment", "--file", staged, "--itemid", item_id)


def inside(base, *names):
    """base with names below it, None unless each name is one plain file name of this system and
    the path stays in base."""
    # the names come from the vault, where an attachment's file name can hold anything
    for name in names:
        if (
            name in ("", ".", "..")
            or "\0" in name
            or os.path.basename(name) != name
            or os.path.splitdrive(name)[0]
        ):
            return None
    path = os.path.join(base, *names)
    root = os.path.realpath(base)
    try:
        if os.path.commonpath([root, os.path.realpath(path)]) == root:
            return path
    except ValueError:
        pass
    return None


def shared_files(backup, item_id, names):
    """The names among the item's files that open the same file as another of them.

    A file system that ignores case (or how an accented letter is encoded), as on Windows
    and macOS, unzips two such members into one file that holds the bytes of only one.
    """
    paths = [inside(backup.path("item-attachments"), item_id, name) for name in names]
    shared = set()
    for index, path in enumerate(paths):
        for other in range(index + 1, len(paths)):
            if path is None or paths[other] is None:
                continue
            both = os.path.isfile(path) and os.path.isfile(paths[other])
            if both and os.path.samefile(path, paths[other]):
                shared.update((names[index], names[other]))
    return shared


def windows_allows(name):
    """Whether Windows allows the file name, so that unzipping there keeps it."""
    if any(char in NOT_ON_WINDOWS or ord(char) < 32 for char in name):
        return False
    if name.endswith((".", " ")):
        return False
    return name.split(".")[0].rstrip(" ").upper() not in DEVICES


def renamed_on_windows(names):
    """The names among the item's files that Windows does not allow, and those that unzip
    there into the same file as one of them.

    Python's zipfile on Windows writes a_b.txt for a:b.txt and notes for notes., over any
    file of that name, and Expand-Archive refuses such a name or writes it elsewhere.
    """

    def unzipped(name):
        return name.translate(WINDOWS_UNZIP).rstrip(" .").casefold()

    odd = {name for name in names if not windows_allows(name)}
    spots = {unzipped(name) for name in odd}
    return odd | {name for name in names if unzipped(name) in spots}


def packed(backup, item_id, member):
    """The bytes of an attachment's member in backup.zip."""
    with zipfile.ZipFile(backup.path(ARCHIVE)) as archive:
        return archive.read("item-attachments/" + item_id + "/" + member)


def import_trash(bw, backup, progress, options):
    """Whether the trash is imported now, as personal items outside the trash."""
    step("Bringing back the trash")
    trashed = backup.moved()
    if not trashed:
        result("The backup has no trash")
        return False
    if progress.done("trash"):
        result("Imported by an earlier run")
        return False
    if imported_earlier(bw, progress, "trash", "the trash"):
        return True
    if options.trash is None:
        wanted = yes_or_no(
            f"The backup has {len(trashed)} items in the trash. Bring them back as items "
            "outside the trash?",
            "--trash or --no-trash",
        )
    else:
        wanted = options.trash
    if not wanted:
        result("Left out")
        return False
    path = backup.path("trash-import.json")
    with open(path, "w", encoding="utf-8") as file:
        items = [{k: v for k, v in item.items() if k != "id"} for item in trashed]
        json.dump({"encrypted": False, "items": items}, file)
    try:
        import_once(bw, progress, "trash", None, path)
    finally:
        os.remove(path)
    result(
        f"{len(trashed)} items, as personal items in no folder. Move them to the trash in the "
        "web vault if that is where they belong."
    )
    return True


def count(bw, backup, orgs, trash):
    step("Counting the account against the backup")
    bw.run("sync")
    account = not_trashed(account_items(bw))
    restored = not_trashed(backup.restored(orgs.skipped, trash))
    numbers = []
    for name, items in (("The account:", account), ("The backup: ", restored)):
        numbers.append((len(items), attachment_count(items)))
        result(f"{name} {numbers[-1][0]} items, {numbers[-1][1]} attachments")
    if numbers[0] == numbers[1]:
        result("They match")
    else:
        problem("They differ. Each line marked ! above is a part that did not come back.")


def show_legacy_passwords(backup, options):
    notes = backup.legacy_notes()
    if not notes:
        return
    step("Showing the password fields of an earlier bwtidy version")
    if options.legacy_passwords is None:
        wanted = yes_or_no("Show them now?", "--show-legacy-passwords or --hide-legacy-passwords")
    else:
        wanted = options.legacy_passwords
    if not wanted:
        result("Not shown")
        return
    for name, fields in notes:
        result("Note " + json.dumps(name) + ":")
        for field in fields:
            result("  " + field.get("name") + ": " + json.dumps(field.get("value")))


def clean_up(bw, directory, options):
    step("Cleaning up")
    logout = options.logout
    if logout is None:
        logout = yes_or_no("Log bw out?", "--logout or --no-logout")
    if logout:
        bw.run("logout")
        result("bw is logged out")
    keep = options.keep_files
    if keep is None:
        keep = not yes_or_no(
            "Delete this directory with every decrypted file?", "--keep-files or --delete-files"
        )
    if keep:
        result("The decrypted files stay. Delete this directory once you are done.")
        return
    # Windows cannot delete the current directory
    os.chdir(os.path.dirname(directory))
    shutil.rmtree(directory, ignore_errors=True)
    if os.path.exists(directory):
        problem("Some files remain in the restore directory. Delete them by hand.")
    else:
        result("The directory with the decrypted files is deleted")


if __name__ == "__main__":
    sys.exit(main())
