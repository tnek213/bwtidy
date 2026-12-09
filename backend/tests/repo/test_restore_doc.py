"""docs/restore.md and docs/restore.py, the page and the script every backup holds.

The script runs on a stock python3 (Python 3.8 or later and its standard library only) on
Linux, macOS or Windows, so it can count on neither bwtidy nor a package to install. These
tests run it against a fake bw. What it does against a real account is test_backup_import.py's.
"""

import ast
import os
import re
import shutil
import subprocess
import sys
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
    assert all(any(k.arg == "encoding" for k in call.keywords) for call in calls)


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
    ## the run keeps its own CLI state out of BITWARDENCLI_APPDATA_DIR of the session it got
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
    account.set(upload_error=f"Error for {SESSION} with {'A' * 60}")
    done = run_script(backup, account, *QUIET)
    assert done.returncode == 0, done.stderr
    line, differ = problems(done)
    assert line.startswith("attachment att-1 of backup item old-login: bw could not upload it:")
    assert differ.startswith("They differ.")
    assert "[session key]" in line
    assert SESSION not in done.stdout
    assert "A" * 40 not in done.stdout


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
    assert "Expand-Archive -LiteralPath backup.zip -DestinationPath ." in commands


def test_the_page_decrypts_into_ram_on_linux():
    linux, macos, _ = next(g for g in GROUPS if "age -d" in g[0])
    assert "/dev/shm/" in linux
    ## macOS has no /dev/shm
    assert "/dev/shm" not in macos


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
