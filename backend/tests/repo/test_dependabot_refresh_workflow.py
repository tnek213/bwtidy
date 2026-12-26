"""The safety of .github/workflows/dependabot-refresh.yml, which writes to Dependabot's pull
requests with a token that can write (dev/release.md, The refresh of Dependabot's pull requests).

Only the job refresh runs anything, main's scripts on the pull request's lock and manifest
files, with a token that can only read. The job that writes runs nothing and sends only the two
files the refresh writes.
"""

import base64
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
TEXT = (WORKFLOWS / "dependabot-refresh.yml").read_text()
WORKFLOW = yaml.safe_load(TEXT)
## YAML 1.1 reads the key on as true
TRIGGERS = WORKFLOW[True]
CHECK = WORKFLOW["jobs"]["check"]
REFRESH = WORKFLOW["jobs"]["refresh"]
COMMIT = WORKFLOW["jobs"]["commit"]
STEPS = CHECK["steps"] + REFRESH["steps"] + COMMIT["steps"]
NAMED = {step.get("name"): step for step in STEPS}
TRIGGER = yaml.safe_load((WORKFLOWS / "dependabot-cli-pin-trigger.yml").read_text())
PREFIXES = ["dependabot/uv/backend/", "dependabot/npm_and_yarn/frontend/"]
REPO = "tnek213/bwtidy"
SHA = "a" * 40
LOCK = "demo/uv.lock"
LIST = "frontend/src/about/thirdParty.json"


def test_it_runs_only_for_dependabots_backend_and_frontend_pull_requests_or_by_hand_on_main():
    assert set(TRIGGERS) == {"workflow_run", "workflow_dispatch"}
    assert TRIGGERS["workflow_run"] == {
        "workflows": [TRIGGER["name"]],
        "types": ["completed"],
        "branches": [f"{prefix}**" for prefix in PREFIXES],
    }
    condition = " ".join(CHECK["if"].split())
    assert condition == (
        "(github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main') || "
        "(github.event_name == 'workflow_run' && "
        "github.event.workflow_run.event == 'pull_request' && "
        "github.event.workflow_run.head_repository.full_name == github.repository && "
        f"(startsWith(github.event.workflow_run.head_branch, '{PREFIXES[0]}') || "
        f"startsWith(github.event.workflow_run.head_branch, '{PREFIXES[1]}')))"
    )
    assert CHECK["steps"] == [NAMED["Check the pull request"]]
    assert REFRESH["needs"] == "check"
    assert COMMIT["needs"] == ["check", "refresh"]
    assert COMMIT["if"] == "${{ needs.refresh.outputs.changed == 'true' }}"


def test_its_steps_stop_on_a_failure_in_a_pipe():
    ## GitHub's default bash has no pipefail, bash by name has
    assert WORKFLOW["defaults"] == {"run": {"shell": "bash"}}
    assert all("shell" not in step for step in STEPS)


def test_one_commit_per_pull_request_at_a_time():
    assert "concurrency" not in WORKFLOW
    assert COMMIT["concurrency"] == {
        "group": "dependabot-refresh-${{ needs.check.outputs.number }}",
        "cancel-in-progress": False,
    }


def test_no_github_token_can_write():
    assert WORKFLOW["permissions"] == {}
    assert CHECK["permissions"] == {"pull-requests": "read"}
    assert REFRESH["permissions"] == {"contents": "read"}
    assert COMMIT["permissions"] == {"contents": "read"}


def test_it_takes_only_the_branch_and_commit_from_the_triggering_run():
    assert set(re.findall(r"github\.event\.workflow_run\.[\w.]+", TEXT)) == {
        "github.event.workflow_run.event",
        "github.event.workflow_run.head_repository.full_name",
        "github.event.workflow_run.head_branch",
        "github.event.workflow_run.head_sha",
    }
    ## the branch reaches the shell only through the environment
    for step in STEPS:
        assert "${{" not in step.get("run", "")


def test_the_refresh_checks_out_main_without_credentials_and_has_no_cache():
    [checkout] = [s for s in REFRESH["steps"] if s.get("uses", "").startswith("actions/checkout@")]
    ## no ref: the default branch, as the check lets a run by hand start only from main
    assert checkout["with"] == {"persist-credentials": False, "fetch-depth": 0}
    ## the token's own cache access, which a package could use without setup-uv
    assert REFRESH["cache-mode"] == "none"
    [uv] = [s for s in REFRESH["steps"] if s.get("uses", "").startswith("astral-sh/setup-uv@")]
    assert uv["with"] == {"enable-cache": False}
    assert not [s for s in STEPS if s.get("uses", "").startswith("actions/cache@")]


def test_the_refresh_takes_the_files_before_it_runs_anything():
    names = [step.get("name") or step["uses"].split("@")[0] for step in REFRESH["steps"]]
    assert names[:3] == [
        "actions/checkout",
        "Take the lock and manifest files",
        "astral-sh/setup-uv",
    ]


def test_only_the_take_step_sees_the_pull_requests_commit():
    take = NAMED["Take the lock and manifest files"]
    assert take["env"] == {"SHA": "${{ needs.check.outputs.sha }}"}
    for step in REFRESH["steps"]:
        if step is not take:
            assert "needs.check" not in json.dumps(step)


def test_the_commit_checks_out_nothing_and_runs_nothing_it_receives():
    uses = [step.get("uses", "") for step in COMMIT["steps"]]
    assert [use.split("@")[0] for use in uses if use] == [
        "actions/download-artifact",
        "actions/create-github-app-token",
    ]
    script = NAMED["Commit the refresh"]["run"]
    assert "bash " not in script
    assert "source " not in script


def app_token_steps(steps: list[dict]) -> list[dict]:
    return [s for s in steps if s.get("uses", "").startswith("actions/create-github-app-token@")]


def test_only_the_app_token_writes_and_only_the_commit_sees_its_secrets():
    [app] = app_token_steps(COMMIT["steps"])
    assert app["id"] == "app"
    assert app["with"] == {
        "client-id": "${{ secrets.DEPENDABOT_APP_CLIENT_ID }}",
        "private-key": "${{ secrets.DEPENDABOT_APP_PRIVATE_KEY }}",
        "repositories": "${{ github.event.repository.name }}",
        "permission-contents": "write",
    }
    commit = NAMED["Commit the refresh"]
    assert commit["env"]["GH_TOKEN"] == "${{ steps.app.outputs.token }}"
    ## the token comes right before the commit, after everything else ran
    names = [step.get("name") or step.get("id") for step in COMMIT["steps"]]
    assert names[-3:] == ["Check the app's secrets", "app", "Commit the refresh"]
    secrets = set(re.findall(r"secrets\.\w+", TEXT))
    assert secrets == {"secrets.DEPENDABOT_APP_CLIENT_ID", "secrets.DEPENDABOT_APP_PRIVATE_KEY"}
    every_step = [step for job in WORKFLOW["jobs"].values() for step in job["steps"]]
    for step in every_step:
        if step not in COMMIT["steps"][-3:]:
            assert "secrets." not in json.dumps(step)


def fake_bin(tmp_path: Path, gh: str) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "gh").write_text(f"#!/bin/sh\n{gh}\n")
    (bin_dir / "gh").chmod(0o755)
    output = tmp_path / "output"
    output.touch()
    return {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "GITHUB_REPOSITORY": REPO,
        "RUNNER_TEMP": str(tmp_path),
        "HOME": str(tmp_path),
    }


def run_step(name: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", NAMED[name]["run"]],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


BRANCH = f"{PREFIXES[0]}uv-minor-and-patch-1a2b3c"
PULL_REQUEST = ["dependabot[bot]", REPO, BRANCH, SHA, "main"]


def check_pull_request(
    tmp_path: Path,
    fields: list[str],
    run: dict[str, str] | None = None,
    numbers: str = "606",
    author: str = "dependabot[bot]",
) -> subprocess.CompletedProcess:
    """Run the check by hand for 606, or for the triggering run of a branch and commit."""
    listing = "\t".join(fields)
    calls = tmp_path / "calls"
    gh = (
        f'echo "$*" >>{calls}\n'
        f'case "$*" in *--method*) printf "{numbers}" ;; '
        f"*/commits/*) printf '%s' '{author}' ;; "
        f"*) printf '%s\\n' '{listing}' ;; esac"
    )
    env = fake_bin(tmp_path, gh)
    if run is None:
        env.update(GITHUB_EVENT_NAME="workflow_dispatch", NUMBER="606", RUN_BRANCH="", RUN_SHA="")
    else:
        env.update(GITHUB_EVENT_NAME="workflow_run", NUMBER="", **run)
    return run_step("Check the pull request", tmp_path, env)


@pytest.mark.parametrize(
    "branch", [BRANCH, f"{PREFIXES[1]}npm-minor-and-patch-4d5e6f", f"{PREFIXES[1]}vite-9.0.0"]
)
def test_the_check_passes_dependabots_backend_and_frontend_pull_requests(tmp_path, branch):
    fields = ["dependabot[bot]", REPO, branch, SHA, "main", "open"]
    answer = check_pull_request(tmp_path, fields)
    assert answer.returncode == 0, answer.stderr
    outputs = (tmp_path / "output").read_text().splitlines()
    assert outputs == ["number=606", f"ref={branch}", f"sha={SHA}"]


def test_the_check_finds_the_pull_request_of_the_triggering_run(tmp_path):
    run = {"RUN_BRANCH": BRANCH, "RUN_SHA": SHA}
    answer = check_pull_request(tmp_path, [*PULL_REQUEST, "open"], run, numbers="606\\n")
    assert answer.returncode == 0, answer.stderr
    calls = (tmp_path / "calls").read_text().splitlines()
    assert calls == [
        f"api --method GET repos/{REPO}/pulls -f state=open -f base=main "
        f"-f head=tnek213:{BRANCH} --jq .[].number",
        f"api repos/{REPO}/pulls/606 --jq "
        '[.user.login, .head.repo.full_name // "", .head.ref, .head.sha, .base.ref, .state] | @tsv',
        f'api repos/{REPO}/commits/{SHA} --jq .author.login // ""',
    ]


@pytest.mark.parametrize("author", ["bwtidy-dependabot-tnek213[bot]", "github-actions[bot]", ""])
def test_the_check_stops_quietly_on_a_commit_that_is_not_dependabots(tmp_path, author):
    run = {"RUN_BRANCH": BRANCH, "RUN_SHA": SHA}
    answer = check_pull_request(
        tmp_path, [*PULL_REQUEST, "open"], run, numbers="606\\n", author=author
    )
    assert answer.returncode == 0, answer.stderr
    assert "not Dependabot, so nothing runs" in answer.stdout
    assert (tmp_path / "output").read_text() == ""
    assert REFRESH["if"] == "${{ needs.check.outputs.sha != '' }}"


def test_a_run_by_hand_goes_on_after_a_commit_that_is_not_dependabots(tmp_path):
    answer = check_pull_request(tmp_path, [*PULL_REQUEST, "open"], author="someone")
    assert answer.returncode == 0, answer.stderr
    assert (tmp_path / "output").read_text().startswith("number=606")


def test_no_secret_reaches_the_workflow_or_a_job_as_a_whole():
    assert "env" not in WORKFLOW
    for job in WORKFLOW["jobs"].values():
        assert "env" not in job
        assert "secrets" not in job


@pytest.mark.parametrize(
    ("run", "numbers", "message"),
    [
        ({"RUN_BRANCH": "feature", "RUN_SHA": SHA}, "606\\n", "not on a Dependabot branch"),
        ({"RUN_BRANCH": f"{PREFIXES[0]}x&head=y", "RUN_SHA": SHA}, "606\\n", "not on a Dependabot"),
        (
            {"RUN_BRANCH": "dependabot/uv/demo/demo-uv-minor-and-patch", "RUN_SHA": SHA},
            "606\\n",
            "not on a Dependabot branch",
        ),
        ({"RUN_BRANCH": BRANCH, "RUN_SHA": "abc"}, "606\\n", "not on a Dependabot branch"),
        ({"RUN_BRANCH": BRANCH, "RUN_SHA": SHA}, "", "found 0 open pull requests"),
        ({"RUN_BRANCH": BRANCH, "RUN_SHA": SHA}, "606\\n607\\n", "found 2 open pull requests"),
        ({"RUN_BRANCH": BRANCH, "RUN_SHA": "b" * 40}, "606\\n", "has moved on"),
        ({"RUN_BRANCH": f"{PREFIXES[0]}other", "RUN_SHA": SHA}, "606\\n", "has moved on"),
    ],
)
def test_the_check_refuses_a_triggering_run_it_cannot_match(tmp_path, run, numbers, message):
    answer = check_pull_request(tmp_path, [*PULL_REQUEST, "open"], run, numbers=numbers)
    assert answer.returncode == 1
    assert message in answer.stderr
    assert (tmp_path / "output").read_text() == ""


@pytest.mark.parametrize("number", ["", "0", "1e3", "606/../607"])
def test_the_check_refuses_a_number_that_is_not_one(tmp_path, number):
    env = fake_bin(tmp_path, "exit 9")
    env.update(GITHUB_EVENT_NAME="workflow_dispatch", NUMBER=number, RUN_BRANCH="", RUN_SHA="")
    answer = run_step("Check the pull request", tmp_path, env)
    assert answer.returncode == 1
    assert "is not the number of a pull request" in answer.stderr


@pytest.mark.parametrize(
    ("index", "value"),
    [
        (0, "someone"),
        (1, "someone/bwtidy"),
        (1, ""),
        (2, "dependabot/npm_and_yarn/docker/bitwarden-cli/x"),
        (2, f"{PREFIXES[0]}x;touch y"),
        (3, "abc"),
        (4, "feature"),
        (5, "closed"),
    ],
)
def test_the_check_refuses_any_other_pull_request(tmp_path, index, value):
    fields = [*PULL_REQUEST, "open"]
    fields[index] = value
    answer = check_pull_request(tmp_path, fields)
    assert answer.returncode == 1
    assert "not an open Dependabot bump of the backend or the frontend" in answer.stderr
    assert (tmp_path / "output").read_text() == ""


## --- the hand-over from refresh to commit


def git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(
        ["git", "-C", str(cwd), *args], env=env, capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def checkout(tmp_path):
    """The pull request's checkout as refresh sees it, with its RUNNER_TEMP beside it."""
    work = tmp_path / "work"
    (work / "demo").mkdir(parents=True)
    (work / "frontend" / "src" / "about").mkdir(parents=True)
    (work / LOCK).write_text("lock 1\n")
    (work / LIST).write_text("[1]\n")
    git(work, "init", "-q")
    git(work, "add", ".")
    git(work, "-c", "user.name=t", "-c", "user.email=t@bwtidy.example", "commit", "-qm", "x")
    (tmp_path / "temp").mkdir()
    return work


GIT_USER = ["-c", "user.name=t", "-c", "user.email=t@bwtidy.example"]


def commit_all(work: Path) -> None:
    git(work, "add", "-A")
    git(work, *GIT_USER, "commit", "-qm", "y")


@pytest.fixture
def upstream(tmp_path):
    """The repo on GitHub: main, and the pull request's branch pr checked out to commit on."""
    repo = tmp_path / "upstream"
    for path, text in {
        LOCK: "lock 1\n",
        LIST: "[1]\n",
        "backend/uv.lock": "backend 1\n",
        "scripts/third-party": "main's\n",
    }.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo.parent, "init", "-q", "-b", "main", str(repo))
    commit_all(repo)
    git(repo, "checkout", "-q", "-b", "pr")
    return repo


def advance_main(repo: Path) -> None:
    git(repo, "checkout", "-q", "main")
    (repo / "scripts" / "third-party").write_text("main's newer\n")
    (repo / "backend" / "uv.lock").write_text("backend on main\n")
    commit_all(repo)
    git(repo, "checkout", "-q", "pr")


def take_files(tmp_path: Path, upstream: Path) -> tuple[subprocess.CompletedProcess, Path, str]:
    """Run the step in a checkout of main as refresh sees it, for the tip of pr."""
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", "-b", "main", str(upstream), str(work))
    sha = git(upstream, "rev-parse", "pr").strip()
    env = fake_bin(tmp_path, "exit 9")
    env.update(SHA=sha, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return run_step("Take the lock and manifest files", work, env), work, sha


def tree(repo: Path, rev: str) -> dict[str, str]:
    names = git(repo, "ls-tree", "-r", "--name-only", rev).splitlines()
    return {name: git(repo, "show", f"{rev}:{name}") for name in names}


def working_tree(work: Path) -> dict[str, str]:
    files = [p for p in work.rglob("*") if ".git" not in p.relative_to(work).parts]
    return {p.relative_to(work).as_posix(): p.read_text() for p in files if p.is_file()}


def assert_holds_the_commit(work: Path, sha: str) -> None:
    assert working_tree(work) == tree(work, sha)
    assert git(work, "rev-parse", "HEAD").strip() == sha
    assert git(work, "status", "--porcelain", "--untracked-files=all") == ""


def assert_holds_main(work: Path) -> None:
    assert working_tree(work) == tree(work, "origin/main")
    assert git(work, "rev-parse", "HEAD") == git(work, "rev-parse", "origin/main")


def test_the_take_passes_a_bump_and_the_refresh_commit(tmp_path, upstream):
    (upstream / "backend" / "uv.lock").write_text("backend 2\n")
    commit_all(upstream)
    (upstream / LIST).write_text("[2]\n")
    commit_all(upstream)
    answer, work, sha = take_files(tmp_path, upstream)
    assert answer.returncode == 0, answer.stderr
    assert_holds_the_commit(work, sha)


def test_the_take_builds_the_tree_of_a_branch_behind_main_as_the_commit_has_it(tmp_path, upstream):
    (upstream / "backend" / "uv.lock").write_text("backend 2\n")
    commit_all(upstream)
    advance_main(upstream)
    answer, work, sha = take_files(tmp_path, upstream)
    assert answer.returncode == 0, answer.stderr
    ## the files and scripts of the commit where the branch left main, as a checkout of the
    ## pull request's commit had them, and none of main's newer ones
    assert_holds_the_commit(work, sha)
    assert (work / "scripts" / "third-party").read_text() == "main's\n"
    assert (work / "backend" / "uv.lock").read_text() == "backend 2\n"


def test_the_take_writes_only_the_changed_files_from_the_commit(tmp_path, upstream):
    (upstream / LIST).write_text("[2]\n")
    commit_all(upstream)
    answer, work, _ = take_files(tmp_path, upstream)
    assert answer.returncode == 0, answer.stderr
    restores = [
        line
        for line in NAMED["Take the lock and manifest files"]["run"].splitlines()
        if '"$SHA"' in line and "restore" in line
    ]
    assert restores == ['git restore --source "$SHA" --worktree -- "${files[@]}"']
    assert (work / LIST).read_text() == "[2]\n"


@pytest.mark.parametrize("path", ["scripts/third-party", ".github/workflows/ci.yml"])
def test_the_take_refuses_any_other_file(tmp_path, upstream, path):
    (upstream / LIST).write_text("[2]\n")
    (upstream / path).parent.mkdir(parents=True, exist_ok=True)
    (upstream / path).write_text("changed\n")
    commit_all(upstream)
    answer, work, _ = take_files(tmp_path, upstream)
    assert answer.returncode == 1
    assert f"changes {path}, which is not a lock or manifest file" in answer.stderr
    assert_holds_main(work)


def test_the_take_counts_both_paths_of_a_rename(tmp_path, upstream):
    git(upstream, "mv", "scripts/third-party", "backend/uv.lock.new")
    git(upstream, "rm", "-q", "backend/uv.lock")
    git(upstream, "mv", "backend/uv.lock.new", "backend/uv.lock")
    commit_all(upstream)
    answer, work, _ = take_files(tmp_path, upstream)
    assert answer.returncode == 1
    assert "changes scripts/third-party" in answer.stderr
    assert_holds_main(work)


def test_the_take_refuses_a_symbolic_link(tmp_path, upstream):
    (upstream / LOCK).unlink()
    (upstream / LOCK).symlink_to("../scripts/third-party")
    commit_all(upstream)
    answer, work, _ = take_files(tmp_path, upstream)
    assert answer.returncode == 1
    assert f"leaves {LOCK} as mode '120000', not a plain file" in answer.stderr
    assert_holds_main(work)


def test_the_take_refuses_an_executable(tmp_path, upstream):
    (upstream / LOCK).write_text("lock 2\n")
    (upstream / LOCK).chmod(0o755)
    commit_all(upstream)
    answer, work, _ = take_files(tmp_path, upstream)
    assert answer.returncode == 1
    assert f"leaves {LOCK} as mode '100755', not a plain file" in answer.stderr
    assert_holds_main(work)


def test_the_take_refuses_a_deleted_file(tmp_path, upstream):
    git(upstream, "rm", "-q", LOCK)
    commit_all(upstream)
    answer, work, _ = take_files(tmp_path, upstream)
    assert answer.returncode == 1
    assert f"leaves {LOCK} as mode '', not a plain file" in answer.stderr
    assert_holds_main(work)


def test_the_take_refuses_a_commit_that_changes_nothing(tmp_path, upstream):
    answer, work, _ = take_files(tmp_path, upstream)
    assert answer.returncode == 1
    assert "changes no file" in answer.stderr
    assert_holds_main(work)


def collect(tmp_path: Path, work: Path) -> subprocess.CompletedProcess:
    env = fake_bin(tmp_path, "exit 9")
    env["RUNNER_TEMP"] = str(tmp_path / "temp")
    return run_step("Collect the changed files", work, env)


def test_the_collect_hands_over_only_the_changed_files(tmp_path, checkout):
    (checkout / LOCK).write_text("lock 2\n")
    answer = collect(tmp_path, checkout)
    assert answer.returncode == 0, answer.stderr
    assert (tmp_path / "output").read_text() == "changed=true\n"
    handed = tmp_path / "temp" / "refresh"
    assert sorted(p.relative_to(handed).as_posix() for p in handed.rglob("*") if p.is_file()) == [
        LOCK
    ]


def test_the_collect_says_when_nothing_changed(tmp_path, checkout):
    answer = collect(tmp_path, checkout)
    assert answer.returncode == 0, answer.stderr
    assert (tmp_path / "output").read_text() == "changed=false\n"


@pytest.mark.parametrize("path", ["new.txt", "backend/uv.lock"])
def test_the_collect_refuses_any_other_change(tmp_path, checkout, path):
    (checkout / LIST).write_text("[2]\n")
    (checkout / path).parent.mkdir(parents=True, exist_ok=True)
    (checkout / path).write_text("x\n")
    answer = collect(tmp_path, checkout)
    assert answer.returncode == 1
    assert path in answer.stderr
    assert (tmp_path / "output").read_text() == ""


def commit_step(tmp_path: Path, files: dict[str, str]) -> tuple[subprocess.CompletedProcess, Path]:
    handed = tmp_path / "refresh"
    for path, text in files.items():
        (handed / path).parent.mkdir(parents=True, exist_ok=True)
        (handed / path).write_text(text)
    handed.mkdir(exist_ok=True)
    request = tmp_path / "request.json"
    gh = f'cp "$4" {request}\necho https://github.com/{REPO}/commit/{"b" * 40}'
    env = fake_bin(tmp_path, gh)
    env.update(REF=BRANCH, SHA=SHA)
    return run_step("Commit the refresh", tmp_path, env), request


def encoded(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


@pytest.mark.parametrize(
    ("files", "headline"),
    [
        ({LOCK: "l\n", LIST: "[]\n"}, "Refresh the demo's lock and the About page's list"),
        ({LOCK: "l\n"}, "Lock the demo at the backend's new versions"),
        ({LIST: "[]\n"}, "List the new versions on the About page"),
    ],
)
def test_the_commit_sends_the_handed_over_files_to_the_api(tmp_path, files, headline):
    answer, request = commit_step(tmp_path, files)
    assert answer.returncode == 0, answer.stderr
    sent = json.loads(request.read_text())
    assert "createCommitOnBranch" in sent["query"]
    assert sent["variables"]["input"] == {
        "branch": {"repositoryNameWithOwner": REPO, "branchName": BRANCH},
        "expectedHeadOid": SHA,
        "message": {"headline": headline},
        "fileChanges": {
            "additions": [
                {"path": path, "contents": encoded(text)} for path, text in sorted(files.items())
            ]
        },
    }


def test_the_commit_sends_a_lock_longer_than_one_argument_may_be(tmp_path):
    ## the real demo lock in base64 is over the 128 KiB of one argument on Linux
    big = "x" * 300_000 + "\n"
    answer, request = commit_step(tmp_path, {LOCK: big})
    assert answer.returncode == 0, answer.stderr
    sent = json.loads(request.read_text())
    [addition] = sent["variables"]["input"]["fileChanges"]["additions"]
    assert addition == {"path": LOCK, "contents": encoded(big)}


@pytest.mark.parametrize("path", ["backend/uv.lock", "scripts/third-party", "demo/../x"])
def test_the_commit_refuses_any_other_file(tmp_path, path):
    answer, request = commit_step(tmp_path, {LOCK: "l\n", path: "x\n"})
    assert answer.returncode == 1
    assert "which it never writes" in answer.stderr
    assert not request.exists()


def test_the_commit_refuses_a_symbolic_link(tmp_path):
    (tmp_path / "secret").write_text("x\n")
    (tmp_path / "refresh" / "demo").mkdir(parents=True)
    (tmp_path / "refresh" / LOCK).symlink_to(tmp_path / "secret")
    answer, request = commit_step(tmp_path, {})
    assert answer.returncode == 1
    assert "not a plain file" in answer.stderr
    assert not request.exists()


def test_the_commit_refuses_an_empty_hand_over(tmp_path):
    answer, request = commit_step(tmp_path, {})
    assert answer.returncode == 1
    assert "handed over no file" in answer.stderr
    assert not request.exists()
