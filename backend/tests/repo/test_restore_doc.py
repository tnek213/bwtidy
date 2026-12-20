"""docs/restore.md and docs/restore.py, the page and the script every backup holds.

The script runs on a stock python3 (Python 3.8 or later and its standard library only) on
Linux, macOS or Windows, so it can count on neither bwtidy nor a package to install. These
tests run it against a fake bw. What it does against a real account is test_backup_import.py's.
"""

import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from tests.support.restore_script import (
    QUIET,
    ROOT,
    SCRIPT,
    SESSION,
    FakeAccount,
    load_script,
    problems,
    run_script,
    write_backup,
)

TEXT = (ROOT / "docs" / "restore.md").read_text()
SOURCE = SCRIPT.read_text()
## the oldest python3 still found on a stock machine (macOS has 3.9 with its developer tools)
OLDEST = (3, 8)
LABELS = (("Linux:", "sh"), ("macOS:", "sh"), ("Windows:", "powershell"))
GROUP = re.compile(
    r"^Linux:\n\n```sh\n(.*?)^```\n\nmacOS:\n\n```sh\n(.*?)^```\n\n"
    r"Windows:\n\n```powershell\n(.*?)^```$",
    re.DOTALL | re.MULTILINE,
)
GROUPS = GROUP.findall(TEXT)
SHELL = re.compile(r"^```(sh|powershell)\n(.*?)^```$", re.DOTALL | re.MULTILINE)
## a password of an item of the backup, which no output may hold
SECRET = "correct-horse-battery"

ACTIVE = {
    "id": "old-login",
    "type": 1,
    "name": "Mail",
    "login": {"username": "me", "password": SECRET},
    "attachments": [{"id": "att-1", "fileName": "codes.txt"}],
}
NOTE = {"id": "old-note", "type": 2, "name": "Note", "notes": "a note", "secureNote": {"type": 0}}
TRASHED = {
    "id": "old-trashed",
    "type": 2,
    "name": "Binned",
    "notes": "binned",
    "deletedDate": "2026-01-01T00:00:00.000Z",
}
FILES = {"old-login/codes.txt": b"codes\n"}


def imported(tree: ast.Module) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


@pytest.fixture
def account(tmp_path: Path) -> FakeAccount:
    """An empty account of the fake bw, unlocked."""
    return FakeAccount(tmp_path, [])


@pytest.fixture
def backup(tmp_path: Path) -> Path:
    """An unzipped backup with an item with an attachment, a note and one item in the trash."""
    directory = tmp_path / "restore"
    write_backup(directory, [ACTIVE, NOTE], trash=[TRASHED], files=FILES)
    return directory


## --- the script itself


def test_the_script_is_python_3_8():
    ast.parse(SOURCE, feature_version=OLDEST)


def test_the_script_needs_only_the_standard_library():
    assert imported(ast.parse(SOURCE)) <= sys.stdlib_module_names


def test_the_script_opens_its_files_as_utf_8():
    ## Windows opens a file in its code page, PYTHONUTF8 aside
    calls = [
        node
        for node in ast.walk(ast.parse(SOURCE))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open"
    ]
    assert calls
    binary = [
        call
        for call in calls
        if len(call.args) > 1
        and isinstance(call.args[1], ast.Constant)
        and "b" in str(call.args[1].value)
    ]
    assert all(
        any(k.arg == "encoding" for k in call.keywords) for call in calls if call not in binary
    )


def test_the_script_says_what_it_does_and_how_to_run_it():
    docstring = ast.get_docstring(ast.parse(SOURCE)) or ""
    assert "python3 restore.py" in docstring
    assert "py restore.py" in docstring


@pytest.fixture(scope="module")
def python38() -> str:
    """A real Python 3.8 from uv, skipped when uv cannot get one."""
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on the PATH, so no Python 3.8")
    command = [uv, "run", "--python", "3.8", "--no-project", "python", "-c"]
    try:
        found = subprocess.run(
            [*command, "import sys; print(sys.executable)"],
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        pytest.skip("uv did not get a Python 3.8 in time")
    if found.returncode != 0:
        pytest.skip(f"uv cannot get a Python 3.8: {found.stderr.strip()[-200:]}")
    return found.stdout.strip()


def test_the_script_restores_under_python_3_8(backup: Path, account: FakeAccount, python38: str):
    done = run_script(backup, account, *QUIET, python=python38)
    assert done.returncode == 0, done.stderr
    assert "  The account: 2 items, 1 attachments" in done.stdout
    assert "  They match" in done.stdout
    helped = run_script(backup, account, "--help", python=python38)
    assert helped.returncode == 0, helped.stderr


def test_the_script_stops_without_bw_under_python_3_8(
    backup: Path, account: FakeAccount, python38: str, tmp_path: Path
):
    env = {"PATH": str(tmp_path / "empty")}
    done = subprocess.run(
        [python38, "restore.py"], cwd=backup, env=env, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 1
    assert "bw (the Bitwarden CLI) is not on your PATH." in done.stdout


## --- a missing bw


@pytest.mark.parametrize(
    ("platform", "names"),
    [
        ("linux", ["npm install -g @bitwarden/cli@", "sudo snap install bw", "platform=linux"]),
        ("darwin", ["npm install -g @bitwarden/cli@", "platform=macos"]),
        ("win32", ["npm install -g @bitwarden/cli@", "choco install bitwarden-cli", "bw.exe"]),
    ],
)
def test_without_bw_it_stops_before_anything_with_a_hint_for_the_system(
    backup: Path, monkeypatch, capsys, platform: str, names: list[str]
):
    script = load_script()
    monkeypatch.setattr(script, "__file__", str(backup / "restore.py"))
    monkeypatch.setattr(sys, "platform", platform)
    ## shutil.which goes by sys.platform too, and on Linux it cannot search the Windows way
    monkeypatch.setattr(script.shutil, "which", lambda tool: None)
    before = sorted(backup.rglob("*"))
    assert script.main([]) == 1
    out, err = capsys.readouterr()
    lines = out.splitlines()
    missing = lines.index("  ! bw (the Bitwarden CLI) is not on your PATH.")
    hint = lines[missing + 1 :]
    assert 1 <= len(hint) <= 2
    for name in names:
        assert name in " ".join(hint), name
    assert f"@bitwarden/cli@{script.CLI_VERSION}`" in hint[0]
    assert err.strip() == "Install what is missing and run the script again."
    assert sorted(backup.rglob("*")) == before


## --- how bw starts on Windows


@pytest.fixture
def npm_bw(tmp_path: Path) -> Path:
    """bw.cmd of an npm install on Windows, with the package's script beside it."""
    folder = tmp_path / "npm"
    script = folder / "node_modules" / "@bitwarden" / "cli" / "build" / "bw.js"
    script.parent.mkdir(parents=True)
    script.write_text("")
    (folder / "bw.cmd").write_text("")
    return folder


def started_on_windows(monkeypatch, backup: Path, bw: Path, node: str | None) -> list[list[str]]:
    """Each command line the script starts for bw on a Windows with bw at bw, node on the
    PATH at node, until it uploads a file whose path holds what cmd.exe would read."""
    script = load_script()
    monkeypatch.setattr(sys, "platform", "win32")
    tools = {"bw": str(bw), "node": node}
    monkeypatch.setattr(script.shutil, "which", lambda tool: tools.get(tool))
    started = []

    def run(command, **kwargs):
        started.append(command)
        return subprocess.CompletedProcess(command, 0, script.CLI_VERSION.encode(), b"")

    monkeypatch.setattr(script.subprocess, "run", run)
    command = script.check_tools(str(backup))
    script.Bw(command, str(backup / "bw-state")).tried(
        "create", "attachment", "--file", "C:\\r\\a&b%PATH%.txt", "--itemid", "id"
    )
    return started


def test_bw_cmd_of_npm_starts_as_node_with_its_script(monkeypatch, backup: Path, npm_bw: Path):
    (npm_bw / "node.exe").write_text("")
    script = str(npm_bw / "node_modules" / "@bitwarden" / "cli" / "build" / "bw.js")
    started = started_on_windows(monkeypatch, backup, npm_bw / "bw.cmd", None)
    assert started == [
        [str(npm_bw / "node.exe"), script, "--version", "--nointeraction"],
        [
            str(npm_bw / "node.exe"),
            script,
            "create",
            "attachment",
            "--file",
            "C:\\r\\a&b%PATH%.txt",
            "--itemid",
            "id",
            "--nointeraction",
        ],
    ]


def test_bw_cmd_of_npm_takes_node_from_the_path(
    monkeypatch, backup: Path, npm_bw: Path, tmp_path: Path
):
    node = str(tmp_path / "nodejs" / "node.exe")
    started = started_on_windows(monkeypatch, backup, npm_bw / "bw.cmd", node)
    assert all(command[0] == node for command in started)


@pytest.mark.parametrize("missing", ["script", "node"])
def test_a_batch_file_without_node_and_its_script_stops_before_bw_runs(
    monkeypatch, backup: Path, npm_bw: Path, missing: str
):
    if missing == "script":
        shutil.rmtree(npm_bw / "node_modules")
        (npm_bw / "node.exe").write_text("")
    with pytest.raises(Exception, match="batch file") as stopped:
        started_on_windows(monkeypatch, backup, npm_bw / "bw.cmd", None)
    assert type(stopped.value).__name__ == "Stop"
    assert "bw.exe" in str(stopped.value)


def test_bw_exe_starts_as_it_is(monkeypatch, backup: Path, tmp_path: Path):
    exe = tmp_path / "bw.exe"
    started = started_on_windows(monkeypatch, backup, exe, None)
    assert [command[0] for command in started] == [str(exe)] * 2
    assert "C:\\r\\a&b%PATH%.txt" in started[1]


def test_every_system_has_a_hint_of_one_or_two_lines():
    script = load_script()
    assert set(script.HINTS["bw"]) == {"linux", "macos", "windows", "other"}
    assert all(1 <= len(lines) <= 2 for lines in script.HINTS["bw"].values())


## --- a run


def test_a_run_with_every_option_reads_nothing_and_restores_the_backup(
    backup: Path, account: FakeAccount
):
    done = run_script(backup, account, *QUIET)
    assert done.returncode == 0, done.stderr
    assert "No answer" not in done.stdout + done.stderr
    assert problems(done) == []
    lines = done.stdout.splitlines()
    assert "  Using the unlocked session of BW_SESSION and BITWARDENCLI_APPDATA_DIR" in lines
    assert "  It is empty" in lines
    assert "  2 of 2 paired" in lines
    assert "  1 uploaded, 0 already there" in lines
    assert "  The account: 2 items, 1 attachments" in lines
    assert "  The backup:  2 items, 1 attachments" in lines
    assert "  They match" in lines
    [mail] = [i for i in account.items() if i["name"] == "Mail"]
    assert [a["fileName"] for a in mail["attachments"]] == ["codes.txt"]
    appdata = Path(f"{account.path}.appdata").read_text().splitlines()
    assert all(Path(path).parent == backup for path in appdata)
    assert not list(backup.glob("bw-session.*"))
    assert ["logout"] not in account.calls()


def test_no_output_holds_a_value_or_the_session_key(backup: Path, account: FakeAccount):
    done = run_script(backup, account, *QUIET)
    assert done.returncode == 0, done.stderr
    for secret in (SECRET, SESSION, "Mail", "codes.txt"):
        assert secret not in done.stdout + done.stderr, secret


def test_each_step_is_one_line_with_short_results(backup: Path, account: FakeAccount):
    done = run_script(backup, account, *QUIET)
    steps = [line for line in done.stdout.splitlines() if not line.startswith(" ")]
    assert steps[0].startswith("The bwtidy restore script. Written for bwtidy ")
    assert steps[1:] == [
        "Checking Python and the Bitwarden CLI",
        "Reading the backup",
        "Logging in",
        "Checking that the account is empty",
        "Checking the organizations",
        "Importing the exports",
        "Pairing the backup items with the imported items",
        "Setting the folders and favorites of organization items",
        "Uploading the attachments",
        "Bringing back the trash",
        "Counting the account against the backup",
        "Cleaning up",
    ]
    assert all(len(line) <= 100 for line in done.stdout.splitlines() if not line.startswith("  !"))


def test_help_lists_an_option_for_every_question(backup: Path, account: FakeAccount):
    done = run_script(backup, account, "--help")
    assert done.returncode == 0
    options = (
        "--server",
        "--email",
        "--yes",
        "--skip-missing-organizations",
        "--trash",
        "--no-trash",
        "--show-legacy-passwords",
        "--hide-legacy-passwords",
        "--logout",
        "--no-logout",
        "--keep-files",
        "--delete-files",
    )
    for option in options:
        assert option in done.stdout, option


@pytest.mark.parametrize(
    ("dropped", "option"),
    [
        ("--no-trash", "--trash or --no-trash"),
        ("--no-logout", "--logout or --no-logout"),
        ("--keep-files", "--keep-files or --delete-files"),
    ],
)
def test_a_question_without_its_option_or_an_answer_stops_naming_the_option(
    backup: Path, account: FakeAccount, dropped: str, option: str
):
    done = run_script(backup, account, *[o for o in QUIET if o != dropped])
    assert done.returncode == 1
    assert done.stderr.startswith("No answer to: ")
    assert f"run the script with {option}." in done.stderr


def test_the_answers_on_stdin_answer_the_questions(backup: Path, account: FakeAccount):
    done = run_script(backup, account, stdin="yes\nno\nn\n")
    assert done.returncode == 0, done.stderr
    assert "  1 items, as personal items in no folder." in done.stdout
    assert "  The account: 3 items, 1 attachments" in done.stdout
    assert backup.is_dir()


def test_the_trash_comes_back_with_trash(backup: Path, account: FakeAccount):
    done = run_script(backup, account, *[o for o in QUIET if o != "--no-trash"], "--trash")
    assert done.returncode == 0, done.stderr
    [binned] = [i for i in account.items() if i["name"] == "Binned"]
    assert not binned.get("deletedDate")
    assert "  The backup:  3 items, 1 attachments" in done.stdout
    assert not (backup / "trash-import.json").exists()


def test_a_second_run_adds_only_what_is_missing_and_says_so(backup: Path, account: FakeAccount):
    assert run_script(backup, account, *QUIET).returncode == 0
    before = account.items()
    earlier = len(account.calls())
    done = run_script(backup, account, *QUIET)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert "  It holds what an earlier run imported. This run adds only what is missing." in lines
    assert "  0 of 1 exports, an earlier run imported the others" in lines
    assert "  0 uploaded, 1 already there" in lines
    assert account.items() == before
    assert not [c for c in account.calls()[earlier:] if c[0] in ("import", "create", "edit")]


## --- a run that stops during an import


def imports(account: FakeAccount) -> list[list[str]]:
    return [c for c in account.calls() if c[0] == "import"]


def saved(directory: Path) -> dict:
    return json.loads((directory / "restore-progress.json").read_text())


def test_a_run_that_stops_after_the_personal_import_goes_on_without_importing_again(
    tmp_path: Path, account: FakeAccount
):
    directory = tmp_path / "restore"
    ## two notes the same but for their ids, which both come back
    twin = {**NOTE, "id": "old-twin"}
    write_backup(directory, [ACTIVE, NOTE, twin], trash=[TRASHED], files=FILES)
    account.set(import_endings=["after"])
    first = run_script(directory, account, *QUIET)
    assert first.returncode == 1
    assert first.stderr.startswith("bw import failed.")
    assert saved(directory)["pending"] == {
        "what": "personal",
        "owner": None,
        "before": 0,
        "adds": 3,
    }
    done = run_script(directory, account, *QUIET)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert "  An earlier run stopped during an import. This run checks whether it finished." in (
        lines
    )
    finished = (
        "  An earlier run stopped after the import of the personal export, which is all there"
    )
    assert finished in lines
    assert "  0 of 1 exports, an earlier run imported the others" in lines
    assert "  1 uploaded, 0 already there" in lines
    assert "  They match" in lines
    assert len(imports(account)) == 1
    assert sorted(i["name"] for i in account.items()) == ["Mail", "Note", "Note"]
    assert "pending" not in saved(directory)
    again = run_script(directory, account, *QUIET)
    assert again.returncode == 0, again.stderr
    assert "  0 uploaded, 1 already there" in again.stdout
    assert len(imports(account)) == 1


def test_a_run_that_stops_before_the_personal_import_adds_anything_imports_it_again(
    backup: Path, account: FakeAccount
):
    account.set(import_endings=["before"])
    assert run_script(backup, account, *QUIET).returncode == 1
    done = run_script(backup, account, *QUIET)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert "  It is empty, so the restore starts from the beginning" in lines
    assert "  The personal export and 0 organization exports" in lines
    assert "  1 uploaded, 0 already there" in lines
    assert len(imports(account)) == 2
    assert sorted(i["name"] for i in account.items()) == ["Mail", "Note"]


def test_a_full_account_that_was_allowed_is_not_asked_again_after_a_stopped_import(
    backup: Path, full: FakeAccount
):
    full.set(import_endings=["before"])
    assert run_script(backup, full, "--yes", *QUIET).returncode == 1
    done = run_script(backup, full, *QUIET)
    assert done.returncode == 0, done.stderr
    ## the items the account held before stay and count
    assert [p for p in problems(done) if not p.startswith("They differ.")] == []
    assert "  An earlier run stopped before the import of the personal export added anything" in (
        done.stdout.splitlines()
    )
    assert len(imports(full)) == 2
    assert sum(i["name"] == "Mail" for i in full.items()) == 1


def test_an_import_that_stopped_halfway_stops_the_next_run_with_what_to_do(
    backup: Path, full: FakeAccount
):
    full.set(import_endings=["halfway"])
    assert run_script(backup, full, "--yes", *QUIET).returncode == 1
    done = run_script(backup, full, *QUIET)
    assert done.returncode == 1
    assert done.stderr.startswith(
        "An earlier run stopped during the import of the personal export and the script cannot "
        "tell whether it finished. Before it the personal vault held 2 items, the import adds 2 "
        "and now it holds 3."
    )
    assert "until 2 items remain" in done.stderr
    assert "Purge vault" in done.stderr
    assert len(imports(full)) == 1
    ## once the account holds what it held before, the next run imports again
    full.save({**full.load(), "store": [i for i in full.items() if i["name"] != "Mail"]})
    after = run_script(backup, full, *QUIET)
    assert after.returncode == 0, after.stderr
    assert len(imports(full)) == 2
    assert sum(i["name"] == "Mail" for i in full.items()) == 1


def test_a_run_that_stops_after_an_organization_import_goes_on_without_importing_again(
    tmp_path: Path, account: FakeAccount
):
    directory = tmp_path / "restore"
    shared = {**NOTE, "id": "old-shared", "name": "Shared", "organizationId": "old-org"}
    write_backup(directory, [ACTIVE, NOTE, shared], files=FILES)
    personal = json.dumps({"encrypted": False, "folders": [], "items": [ACTIVE, NOTE]})
    with zipfile.ZipFile(directory / "personal-export.zip", "w") as export:
        export.writestr("data.json", personal)
    (directory / "raw" / "organizations.json").write_text(
        json.dumps([{"id": "old-org", "name": "Team"}])
    )
    (directory / "org-old-org-export.json").write_text(
        json.dumps({"encrypted": False, "collections": [], "items": [shared]})
    )
    account.set(organizations=[{"id": "org-1", "name": "Team"}], import_endings=["ok", "after"])
    first = run_script(directory, account, *QUIET)
    assert first.returncode == 1
    assert saved(directory)["pending"]["owner"] == "org-1"
    done = run_script(directory, account, *QUIET)
    assert done.returncode == 0, done.stderr
    assert problems(done) == []
    lines = done.stdout.splitlines()
    assert "  It holds what an earlier run imported. This run adds only what is missing." in lines
    assert (
        "  An earlier run stopped after the import of the export of organization old-org, "
        "which is all there" in lines
    )
    assert "  0 of 2 exports, an earlier run imported the others" in lines
    assert "  1 uploaded, 0 already there" in lines
    assert "  They match" in lines
    assert len(imports(account)) == 2
    assert [i["organizationId"] for i in account.items() if i.get("organizationId")] == ["org-1"]


@pytest.mark.parametrize("ending", ["after", "before"])
def test_a_run_that_stops_during_the_trash_import_brings_the_trash_back_once(
    tmp_path: Path, account: FakeAccount, ending: str
):
    directory = tmp_path / "restore"
    trashed = {**TRASHED, "attachments": [{"id": "att-2", "fileName": "old.txt"}]}
    write_backup(
        directory, [ACTIVE, NOTE], trash=[trashed], files={**FILES, "old-trashed/old.txt": b"x"}
    )
    options = [o for o in QUIET if o != "--no-trash"]
    account.set(import_endings=["ok", ending])
    first = run_script(directory, account, *options, "--trash")
    assert first.returncode == 1
    assert saved(directory)["pending"]["what"] == "trash"
    done = run_script(directory, account, *options, "--trash")
    assert done.returncode == 0, done.stderr
    assert problems(done) == []
    assert "  The backup:  3 items, 2 attachments" in done.stdout
    assert "  They match" in done.stdout
    assert len(imports(account)) == (2 if ending == "after" else 3)
    assert sum(i["name"] == "Binned" for i in account.items()) == 1
    [binned] = [i for i in account.items() if i["name"] == "Binned"]
    assert [a["fileName"] for a in binned["attachments"]] == ["old.txt"]
    again = run_script(directory, account, *options, "--trash")
    assert again.returncode == 0, again.stderr
    assert "  Imported by an earlier run" in again.stdout
    assert len(imports(account)) == (2 if ending == "after" else 3)


def test_clean_up_logs_out_and_deletes_the_restore_directory(backup: Path, account: FakeAccount):
    options = [o for o in QUIET if o not in ("--no-logout", "--keep-files")]
    done = run_script(backup, account, *options, "--logout", "--delete-files")
    assert done.returncode == 0, done.stderr
    assert ["logout"] in account.calls()
    assert not backup.exists()
    assert "  The directory with the decrypted files is deleted" in done.stdout


def test_the_script_logs_in_with_its_own_cli_state(backup: Path, account: FakeAccount):
    """Without a session handed over bw logs in through the script, which keeps bw's state in
    the restore directory and the session key out of every output."""
    account.set(status="unauthenticated")
    done = run_script(
        backup,
        account,
        "--server",
        "https://vault.example",
        "--email",
        "me@bwtidy.example",
        *QUIET,
        session=False,
    )
    assert done.returncode == 0, done.stderr
    calls = account.calls()
    assert ["config", "server", "https://vault.example"] in calls
    assert ["login", "me@bwtidy.example", "--raw"] in calls
    assert (backup / "bw-state").is_dir()
    assert SESSION not in done.stdout + done.stderr


def test_a_failing_bw_is_shown_without_what_it_echoes(backup: Path, account: FakeAccount):
    account.set(upload_error=f"Error for {SESSION} and {SECRET} with {'A' * 60}")
    done = run_script(backup, account, *QUIET)
    assert done.returncode == 0, done.stderr
    line, differ = problems(done)
    assert line == "attachment att-1 of backup item old-login: bw could not upload it"
    assert differ.startswith("They differ.")
    assert SESSION not in done.stdout + done.stderr
    assert "A" * 40 not in done.stdout + done.stderr
    assert SECRET not in done.stdout + done.stderr


@pytest.mark.parametrize(
    ("option", "value"), [("--email", "other@example.test"), ("--server", "https://other.example")]
)
def test_an_unlocked_session_must_match_the_requested_destination(
    backup: Path, account: FakeAccount, option: str, value: str
):
    account.set(email="vault@example.test", server="https://vault.example")
    done = run_script(backup, account, option, value, *QUIET)
    assert done.returncode == 1
    assert "The unlocked session is for a different account or server." in done.stderr
    assert account.calls() == [["--version"], ["status"]]


def test_restore_progress_is_tied_to_the_destination(backup: Path, account: FakeAccount):
    account.set(email="vault@example.test", user_id="account-1")
    first = run_script(backup, account, *QUIET)
    assert first.returncode == 0, first.stderr
    account.set(email="other@example.test", user_id="account-2")
    done = run_script(backup, account, *QUIET)
    assert done.returncode == 1
    assert "This directory has restore progress for a different account." in done.stderr
    assert sum(c[0] == "import" for c in account.calls()) == 1


def test_a_failed_sync_uses_a_fixed_diagnostic(backup: Path, account: FakeAccount):
    account.set(version=SECRET, sync_error=f"Error for {SESSION} and {SECRET}")
    done = run_script(backup, account, *QUIET)
    assert done.returncode == 1
    assert done.stderr.startswith("bw sync failed.")
    assert SESSION not in done.stdout + done.stderr
    assert SECRET not in done.stdout + done.stderr


def test_authentication_displays_prompts_with_no_cli_diagnostics(
    backup: Path, account: FakeAccount
):
    account.set(status="unauthenticated", login_error=f"Error for {SESSION} and {SECRET}")
    done = run_script(
        backup,
        account,
        "--server",
        "https://vault.example",
        "--email",
        "me@bwtidy.example",
        *QUIET,
        session=False,
    )
    assert done.returncode == 1
    assert done.stderr.startswith("Master password:\nbw login did not succeed.")
    assert SESSION not in done.stdout + done.stderr
    assert SECRET not in done.stdout + done.stderr


@pytest.mark.parametrize("pointer", ["❯", ">"])
def test_the_prompt_screen_displays_each_two_step_prompt_without_the_entered_code(capsys, pointer):
    module = load_script()
    module.relay_prompts(io.BytesIO(b"? Master password:"))
    menu = f"? Two-step login method:\r\n{pointer} Authenticator App\r\n  Email\r\n"
    module.relay_prompts(io.BytesIO(menu.encode()))
    module.relay_prompts(io.BytesIO(b"\x1b[2K? Two-step login code: 123456"))
    module.relay_prompts(
        io.BytesIO(b"? New device verification required. Enter OTP sent to login email: 123456")
    )
    assert capsys.readouterr().err.splitlines() == [
        "Master password:",
        "Use the arrow keys and Enter. Selected: Authenticator App",
        "Two-step login code:",
        "New device verification required. Enter OTP sent to login email:",
    ]


def test_invalid_options_and_invalid_backup_files_do_not_print_input(
    backup: Path, account: FakeAccount
):
    invalid_option = run_script(backup, account, "--unknown", SECRET)
    assert invalid_option.returncode == 2
    assert SECRET not in invalid_option.stderr
    (backup / "raw" / "archived.json").write_text(json.dumps({SECRET: True}))
    invalid_backup = run_script(backup, account, *QUIET)
    assert invalid_backup.returncode == 1
    assert "could not read or write" in invalid_backup.stderr
    assert SECRET not in invalid_backup.stderr


def test_duplicate_organization_names_stop_even_without_organization_exports(
    backup: Path, account: FakeAccount
):
    account.set(
        organizations=[{"id": "org-one", "name": "Same"}, {"id": "org-two", "name": "Same"}]
    )
    done = run_script(backup, account, *QUIET)
    assert done.returncode == 1
    assert "organizations of the same name" in done.stderr
    assert not any(c[0] == "import" for c in account.calls())


def test_pairing_uses_content_before_the_unique_fallback():
    module = load_script()
    names = module.Names([], [], [])
    exact = {**NOTE, "id": "old-exact"}
    fallback = {**NOTE, "id": "old-fallback", "notes": "original"}
    imported_exact = {**exact, "id": "new-exact"}
    imported_fallback = {**fallback, "id": "new-fallback", "notes": "normalized"}
    new = [imported_exact, imported_fallback]
    assert module.pair([fallback, exact], new, names, names) == {
        "old-exact": imported_exact,
        "old-fallback": imported_fallback,
    }
    assert module.pair([fallback], new, names, names) == {}


@pytest.mark.parametrize(
    ("missing_id", "second"),
    [
        ("att-1", b"\xffsecond\r\n"),
        ("att-2", b"\xffsecond\r\n"),
        ("att-1", b"codes\n"),
    ],
    ids=["first missing", "second missing", "identical contents"],
)
def test_one_missing_duplicate_attachment_is_retried_with_its_original_name(
    tmp_path: Path, account: FakeAccount, missing_id: str, second: bytes
):
    directory = tmp_path / "duplicate"
    attachments = ACTIVE["attachments"]
    assert isinstance(attachments, list)
    item = {**ACTIVE, "attachments": [*attachments, {"id": "att-2", "fileName": "codes.txt"}]}
    files = {**FILES, "old-login/att-2-codes.txt": second}
    missing = "old-login/codes.txt" if missing_id == "att-1" else "old-login/att-2-codes.txt"
    write_backup(
        directory, [item], files={name: data for name, data in files.items() if name != missing}
    )
    first = run_script(directory, account, *QUIET)
    assert first.returncode == 0, first.stderr
    assert f"{missing_id} of backup item old-login: no file in the backup" in first.stdout
    (directory / "item-attachments" / missing).write_bytes(files[missing])

    account.set(download_error=SECRET)
    blocked = run_script(directory, account, *QUIET)
    assert blocked.returncode == 0, blocked.stderr
    assert "bw could not check the files of this name, not uploaded" in blocked.stdout
    assert "0 uploaded, 0 already there" in blocked.stdout
    assert SECRET not in blocked.stdout + blocked.stderr

    account.set(download_error=None)
    after = run_script(directory, account, *QUIET)
    assert after.returncode == 0, after.stderr
    assert "1 uploaded, 1 already there" in after.stdout
    [restored] = account.items()
    expected = [("codes.txt", data) for data in sorted(files.values())]
    assert account.files(restored) == expected

    again = run_script(directory, account, *QUIET)
    assert again.returncode == 0, again.stderr
    assert "0 uploaded, 2 already there" in again.stdout
    [restored] = account.items()
    assert account.files(restored) == expected


@pytest.mark.parametrize("where", ["absolute", "relative"])
def test_an_attachment_file_name_cannot_lead_out_of_the_restore_directory(
    tmp_path: Path, account: FakeAccount, where: str
):
    """A file name from the vault that holds a path is neither read nor written, even when
    the backup holds a file for its second use as <attachmentId>-<fileName>."""
    outside = tmp_path / "outside"
    outside.mkdir()
    planted = outside / "planted"
    name = str(planted) if where == "absolute" else "../../../outside/planted"
    directory = tmp_path / "restore"
    attachments = [{"id": "att-1", "fileName": name}, {"id": "att-2", "fileName": name}]
    write_backup(
        directory,
        [{**ACTIVE, "attachments": attachments}],
        files={f"old-login/att-2-{name}": b"from the vault\n"},
    )
    done = run_script(directory, account, *QUIET)
    assert done.returncode == 0, done.stderr
    assert not planted.exists()
    assert not any(c[:2] == ["create", "attachment"] for c in account.calls())
    found = problems(done)
    for attachment in ("att-1", "att-2"):
        assert (
            f"attachment {attachment} of backup item old-login: its file name is no plain "
            "file name on this system, not uploaded"
        ) in found


def test_an_attachment_file_name_cannot_point_at_another_file_of_the_backup(
    tmp_path: Path, account: FakeAccount
):
    directory = tmp_path / "restore"
    attachments = [{"id": "att-1", "fileName": "../../raw/items.json"}]
    write_backup(directory, [{**ACTIVE, "attachments": attachments}], files=FILES)
    done = run_script(directory, account, *QUIET)
    assert done.returncode == 0, done.stderr
    assert not any(c[:2] == ["create", "attachment"] for c in account.calls())
    assert "att-1 of backup item old-login: its file name is no plain" in done.stdout


def test_attachment_file_names_with_dots_spaces_and_letters_upload(
    tmp_path: Path, account: FakeAccount
):
    names = ["..hidden", "two words.txt", "räksmörgås.pdf", "a..b", "x.tar.gz"]
    directory = tmp_path / "restore"
    attachments = [{"id": f"att-{i}", "fileName": n} for i, n in enumerate(names)]
    write_backup(
        directory,
        [{**ACTIVE, "attachments": attachments}],
        files={f"old-login/{n}": n.encode() for n in names},
    )
    done = run_script(directory, account, *QUIET)
    assert done.returncode == 0, done.stderr
    assert f"{len(names)} uploaded, 0 already there" in done.stdout
    [restored] = account.items()
    assert [a["fileName"] for a in restored["attachments"]] == names


## two attachments of one item whose names differ only in case, with bytes of their own
CASE_TWINS = {
    **ACTIVE,
    "attachments": [
        {"id": "att-1", "fileName": "Codes.txt"},
        {"id": "att-2", "fileName": "codes.txt"},
    ],
}
CASE_FILES = {"old-login/Codes.txt": b"upper\n", "old-login/codes.txt": b"lower\n"}


def pack(directory: Path) -> None:
    """backup.zip in directory with the case twins' members, as docs/restore.md keeps it."""
    with zipfile.ZipFile(directory / "backup.zip", "w") as archive:
        for path, content in CASE_FILES.items():
            archive.writestr(f"item-attachments/{path}", content)


def fold_case(directory: Path) -> None:
    """The case twins as a file system that ignores case unzips them: both names open one
    file, which holds the bytes of the member unzipped last."""
    folder = directory / "item-attachments" / "old-login"
    (folder / "codes.txt").unlink()
    (folder / "Codes.txt").write_bytes(CASE_FILES["old-login/codes.txt"])
    os.link(folder / "Codes.txt", folder / "codes.txt")


def test_attachments_whose_names_differ_only_in_case_keep_their_names_and_bytes(
    tmp_path: Path, account: FakeAccount
):
    directory = tmp_path / "case"
    write_backup(directory, [CASE_TWINS], files=CASE_FILES)
    done = run_script(directory, account, *QUIET)
    assert done.returncode == 0, done.stderr
    assert "2 uploaded, 0 already there" in done.stdout
    [restored] = account.items()
    assert account.files(restored) == [("Codes.txt", b"upper\n"), ("codes.txt", b"lower\n")]


def test_on_a_file_system_that_ignores_case_they_come_from_backup_zip(
    tmp_path: Path, account: FakeAccount
):
    directory = tmp_path / "folded"
    write_backup(directory, [CASE_TWINS], files=CASE_FILES)
    fold_case(directory)
    first = run_script(directory, account, *QUIET)
    assert first.returncode == 0, first.stderr
    assert [line for line in problems(first) if "shares its file" in line] == [
        f"attachment {a} of backup item old-login: shares its file with another attachment, "
        "not uploaded"
        for a in ("att-1", "att-2")
    ]
    assert "Put backup.zip in the restore directory" in first.stdout
    [restored] = account.items()
    assert account.files(restored) == []
    pack(directory)
    after = run_script(directory, account, *QUIET)
    assert after.returncode == 0, after.stderr
    assert not problems(after)
    assert "2 uploaded, 0 already there" in after.stdout
    [restored] = account.items()
    assert account.files(restored) == [("Codes.txt", b"upper\n"), ("codes.txt", b"lower\n")]


## attachments whose file names Windows does not allow, and the names they unzip there into
WINDOWS_NAMES = {
    **ACTIVE,
    "attachments": [
        {"id": "att-1", "fileName": "a:b.txt"},
        {"id": "att-2", "fileName": "a_b.txt"},
        {"id": "att-3", "fileName": "notes."},
        {"id": "att-4", "fileName": "notes"},
        {"id": "att-5", "fileName": "plain.txt"},
    ],
}
WINDOWS_FILES = {
    "old-login/a:b.txt": b"colon\n",
    "old-login/a_b.txt": b"underscore\n",
    "old-login/notes.": b"dot\n",
    "old-login/notes": b"bare\n",
    "old-login/plain.txt": b"plain\n",
}
WINDOWS_UPLOADS = sorted((path.split("/")[1], content) for path, content in WINDOWS_FILES.items())


## what ZipFile.extract does with a member's name when os.path.sep is a backslash, a private
## method that the type stubs leave out
SANITIZE = "_sanitize_windows_name"
WINDOWS_UNZIP = getattr(zipfile.ZipFile, SANITIZE)


def unzip_like_windows(directory: Path) -> None:
    """backup.zip in directory with the attachments' members, unzipped under the names that
    Python's zipfile writes on Windows, a later member over an earlier one of the same name."""
    with zipfile.ZipFile(directory / "backup.zip", "w") as archive:
        for path, content in WINDOWS_FILES.items():
            archive.writestr(f"item-attachments/{path}", content)
    with zipfile.ZipFile(directory / "backup.zip") as archive:
        for member in archive.namelist():
            name = WINDOWS_UNZIP(member, "/")
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(member))


def test_names_windows_does_not_allow_come_from_backup_zip_with_their_own_bytes(
    tmp_path: Path, account: FakeAccount
):
    directory = tmp_path / "windows"
    write_backup(directory, [WINDOWS_NAMES])
    unzip_like_windows(directory)
    assert sorted(p.name for p in (directory / "item-attachments" / "old-login").iterdir()) == [
        "a_b.txt",
        "notes",
        "plain.txt",
    ]
    done = run_script(directory, account, *QUIET)
    assert done.returncode == 0, done.stderr
    assert not problems(done)
    assert "5 uploaded, 0 already there" in done.stdout
    [restored] = account.items()
    assert account.files(restored) == WINDOWS_UPLOADS


def test_without_backup_zip_names_windows_does_not_allow_wait_for_it(
    tmp_path: Path, account: FakeAccount
):
    directory = tmp_path / "windows"
    write_backup(directory, [WINDOWS_NAMES])
    unzip_like_windows(directory)
    (directory / "backup.zip").unlink()
    first = run_script(directory, account, *QUIET)
    assert first.returncode == 0, first.stderr
    assert [line for line in problems(first) if "attachment" in line] == [
        f"attachment att-{n} of backup item old-login: its file name changes when unzipped, "
        "not uploaded"
        for n in range(1, 5)
    ]
    assert "Put backup.zip in the restore directory" in first.stdout
    [restored] = account.items()
    assert account.files(restored) == [("plain.txt", b"plain\n")]
    unzip_like_windows(directory)
    after = run_script(directory, account, *QUIET)
    assert after.returncode == 0, after.stderr
    assert not problems(after)
    assert "4 uploaded, 1 already there" in after.stdout
    [restored] = account.items()
    assert account.files(restored) == WINDOWS_UPLOADS


def test_a_name_unzipped_as_is_on_linux_needs_no_backup_zip(tmp_path: Path, account: FakeAccount):
    directory = tmp_path / "linux"
    write_backup(directory, [WINDOWS_NAMES], files=WINDOWS_FILES)
    done = run_script(directory, account, *QUIET)
    assert done.returncode == 0, done.stderr
    assert not problems(done)
    [restored] = account.items()
    assert account.files(restored) == WINDOWS_UPLOADS


@pytest.mark.parametrize(
    "name",
    [
        "a:b.txt",
        "a*b",
        "a?b",
        'a"b',
        "a<b",
        "a>b",
        "a|b",
        "a\\b",
        "tab\there",
        "notes.",
        "notes ",
        "CON",
        "nul.txt",
        "com1.log",
        "Lpt9",
    ],
)
def test_windows_does_not_allow_these_names(name: str):
    assert not load_script().windows_allows(name)


@pytest.mark.parametrize("name", ["a_b.txt", ".env", "notes.txt", "console.txt", "com10", "x y"])
def test_windows_allows_these_names(name: str):
    assert load_script().windows_allows(name)


def test_a_name_that_unzips_onto_another_on_windows_counts_as_renamed():
    names = ["a:b.txt", "A_B.TXT", "notes.", "notes", "plain.txt", "c_d.txt"]
    assert load_script().renamed_on_windows(names) == {"a:b.txt", "A_B.TXT", "notes.", "notes"}


class StubBw:
    """bw as upload_attachments calls it, keeping each uploaded file's name and bytes."""

    def __init__(self) -> None:
        self.uploads: list[tuple[str, bytes]] = []

    def tried(self, *args: str) -> str:
        # pathlib picks its flavor from os.name, which the test sets to Windows's
        path = args[args.index("--file") + 1]
        with open(path, "rb") as file:
            self.uploads.append((os.path.basename(path), file.read()))
        return "ok"


def test_on_windows_a_name_windows_does_not_allow_is_left_for_linux_or_macos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    directory = tmp_path / "windows"
    write_backup(directory, [WINDOWS_NAMES])
    unzip_like_windows(directory)
    module = load_script()
    backup = module.Backup(str(directory))
    bw = StubBw()
    target = {"id": "new-login", "attachments": []}
    monkeypatch.setattr(module.os, "name", "nt")
    module.upload_attachments(bw, backup, [WINDOWS_NAMES], {"old-login": target})
    monkeypatch.undo()
    shown = capsys.readouterr().out
    assert sorted(bw.uploads) == [
        ("a_b.txt", b"underscore\n"),
        ("notes", b"bare\n"),
        ("plain.txt", b"plain\n"),
    ]
    assert [line.strip() for line in shown.splitlines() if line.strip().startswith("!")] == [
        f"! attachment att-{n} of backup item old-login: Windows does not allow its file name, "
        "not uploaded"
        for n in (1, 3)
    ]
    assert "Copy the restore directory to Linux or macOS" in shown


## --- an account that is not empty


@pytest.fixture
def full(tmp_path: Path) -> FakeAccount:
    """An account that holds two items, one archived and one in the trash, and a folder."""
    store = [
        {"id": "a", "type": 2, "name": "x"},
        {"id": "b", "type": 2, "name": "y", "archivedDate": "2026-01-01T00:00:00.000Z"},
        {"id": "c", "type": 2, "name": "z", "deletedDate": "2026-01-01T00:00:00.000Z"},
    ]
    account = FakeAccount(tmp_path, store)
    account.set(folders=[{"id": None, "name": "No Folder"}, {"id": "f", "name": "Home"}])
    return account


WARNING = (
    "It is not empty: 2 items, 1 archived, 1 in the trash and 1 folders. An import adds the "
    "backup next to them and replaces nothing."
)


@pytest.mark.parametrize("stdin", [None, "no\n", "n\n"], ids=["no answer", "no", "n"])
def test_a_full_account_warns_with_counts_and_stops_without_a_yes(
    backup: Path, full: FakeAccount, stdin: str | None
):
    done = run_script(backup, full, *QUIET, stdin=stdin)
    assert done.returncode == 1
    assert problems(done) == [WARNING]
    assert not [c for c in full.calls() if c[0] in ("import", "create", "edit")]
    assert "--yes" in done.stderr or "Nothing was imported" in done.stderr


@pytest.mark.parametrize(("args", "stdin"), [(["--yes"], None), ([], "yes\n")])
def test_a_full_account_takes_the_import_on_a_yes(
    backup: Path, full: FakeAccount, args: list[str], stdin: str | None
):
    done = run_script(backup, full, *args, *QUIET, stdin=stdin)
    assert done.returncode == 0, done.stderr
    assert problems(done)[0] == WARNING
    assert ["import", "bitwardenjson", str(backup / "data.json")] in full.calls()


## --- the legacy password fields


@pytest.mark.parametrize(
    ("location", "fields"),
    [
        ("items", ["backup-password"]),
        ("archived", ["backup-password", "older-backup-passwords"]),
        ("archived", ["older-backup-passwords"]),
        ("items", []),
    ],
)
def test_the_legacy_password_fields_show_only_when_asked(
    tmp_path: Path, account: FakeAccount, location: str, fields: list[str]
):
    note = {
        "id": "old-renamed",
        "name": "Renamed note",
        "type": 2,
        "secureNote": {"type": 0},
        "fields": [{"name": field, "value": f"old {field}", "type": 1} for field in fields],
    }
    if location == "archived":
        note["archivedDate"] = "2026-01-01T00:00:00.000Z"
    directory = tmp_path / "restore"
    if location == "items":
        write_backup(directory, [note])
    else:
        write_backup(directory, [], archived=[note])
    hidden = run_script(directory, account, *QUIET)
    assert hidden.returncode == 0, hidden.stderr
    said = "It holds password fields of an earlier bwtidy version" in hidden.stdout
    assert said is bool(fields)
    assert "old backup-password" not in hidden.stdout
    assert "old older-backup-passwords" not in hidden.stdout
    options = [o for o in QUIET if o != "--hide-legacy-passwords"]
    shown = run_script(directory, account, *options, "--show-legacy-passwords")
    assert shown.returncode == 0, shown.stderr
    assert ("Renamed note" in shown.stdout) is bool(fields)
    for field in ("backup-password", "older-backup-passwords"):
        assert (f'{field}: "old {field}"' in shown.stdout) is (field in fields)


## --- the page


def test_the_page_has_its_shell_commands_in_groups_of_three():
    assert GROUPS
    for label, _ in LABELS:
        assert TEXT.count(f"\n{label}\n") == len(GROUPS), label
    assert SHELL.findall(TEXT) == [
        block
        for group in GROUPS
        for block in zip([language for _, language in LABELS], group, strict=True)
    ]


def test_each_command_has_a_comment_line_above_it():
    for group in GROUPS:
        for block in group:
            lines = block.splitlines()
            for index, line in enumerate(lines):
                if not line.startswith("#"):
                    assert index and lines[index - 1].startswith("#"), line


def test_the_page_shows_no_program_and_runs_the_script():
    assert "```python" not in TEXT
    assert "python3 -c" not in TEXT
    linux, macos, windows = GROUPS[-1]
    assert "python3 restore.py" in linux
    assert "python3 restore.py" in macos
    assert "py restore.py" in windows


def test_the_page_unzips_with_python_or_expand_archive():
    ## a stock machine has no jq or unzip
    commands = [line for _, block in SHELL.findall(TEXT) for line in block.splitlines()]
    assert not [line for line in commands if line.split()[:1] in (["jq"], ["unzip"])]
    assert commands.count("python3 -m zipfile -e backup.zip .") == 2
    assert any("Expand-Archive -LiteralPath backup.zip -DestinationPath ." in c for c in commands)


def test_the_page_decrypts_into_ram_on_linux():
    linux, macos, _ = next(g for g in GROUPS if "age -d" in g[0])
    assert "[ ! -w /dev/shm ] || base=/dev/shm" in linux
    ## macOS has no /dev/shm
    assert "/dev/shm" not in macos


def test_the_page_installs_a_python_runtime_on_windows():
    assert "py install 3" in GROUPS[0][2]


def test_the_page_places_unzip_after_the_decryption_and_migration_steps():
    assert TEXT.index("age -d -o backup.zip") < TEXT.index("### Migrate a backup")
    assert TEXT.index("### Migrate a backup") < TEXT.index("## Unzip the backup")
    assert "Once decryption succeeds, unzip" in TEXT
    assert "copy `docs/restore.py` from a current bwtidy checkout" in TEXT
    assert "Open those files in a private editor." in TEXT


def test_the_powershell_blocks_avoid_unsupported_commands_and_redirection():
    banned = re.compile(r"&&|\|\||\?\?|\?\.|>|\bpython3\b|\bpython\s+-c\b")
    for _, _, windows in GROUPS:
        assert not banned.search(windows), windows


@pytest.fixture
def pwsh():
    executable = shutil.which("pwsh")
    if executable is None:
        reason = "pwsh is required to parse the PowerShell blocks"
        if os.environ.get("CI") == "true":
            pytest.fail(reason)
        pytest.skip(reason)
    return executable


@pytest.mark.parametrize("block", [g[2] for g in GROUPS], ids=lambda b: b.splitlines()[1])
def test_each_powershell_block_parses(pwsh, block):
    script = f"""$block = @'
{block}'@
$errors = $null
[System.Management.Automation.Language.Parser]::ParseInput(
    $block, [ref]$null, [ref]$errors
) | Out-Null
if ($errors.Count) {{
    $errors | Out-String | Write-Output
    exit 1
}}
"""
    result = subprocess.run(
        [pwsh, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_the_sh_blocks_run_in_bash_3():
    ## macOS has bash 3.2
    for bash4 in ("mapfile", "readarray", "declare -A", ",,}", "^^}"):
        assert bash4 not in TEXT
    assert "mktemp -d -p" not in TEXT
