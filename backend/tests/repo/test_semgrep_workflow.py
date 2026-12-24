"""What .github/workflows/semgrep.yml checks: the code, with named rule packs in a pinned image."""

import re
import shlex
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / ".github" / "workflows" / "semgrep.yml"
WORKFLOW = yaml.safe_load(PATH.read_text())
## YAML 1.1 reads the key on as true
TRIGGERS = WORKFLOW[True]
JOB = WORKFLOW["jobs"]["scan"]
STEPS = JOB["steps"]
SCRIPT = (ROOT / "scripts" / "scanners" / "semgrep").read_text()
PATHS = [
    "backend/src/**",
    "backend/fuzz/**",
    "frontend/src/**",
    "scripts/**",
    "demo/**",
    "**/Dockerfile",
    ".semgrepignore",
    ".github/workflows/semgrep.yml",
]
PACKS = ["p/python", "p/typescript", "p/react", "p/dockerfile", "p/secrets", "p/fastapi"]


def scan() -> dict:
    return next(step for step in STEPS if "scripts/scanners/semgrep" in step.get("run", ""))


def upload() -> dict:
    return next(step for step in STEPS if "upload-sarif" in step.get("uses", ""))


def words() -> list[str]:
    """The Semgrep command in the shared script, without line continuations."""
    command = SCRIPT[SCRIPT.index("semgrep scan") :].replace("\\\n", " ")
    return shlex.split(command)


def option_values(option: str) -> list[str]:
    command = words()
    return [command[i + 1] for i, word in enumerate(command) if word == option]


def test_it_runs_on_a_change_to_the_scanned_code_weekly_and_on_demand():
    assert set(TRIGGERS) == {"pull_request", "push", "schedule", "workflow_dispatch"}
    assert TRIGGERS["pull_request"]["paths"] == PATHS
    assert TRIGGERS["push"] == {"branches": ["main"], "paths": PATHS}
    [schedule] = TRIGGERS["schedule"]
    _minute, _hour, day, month, weekday = schedule["cron"].split()
    assert (day, month) == ("*", "*")
    assert weekday != "*"
    assert "concurrency" in WORKFLOW


def test_the_schedule_takes_a_minute_no_other_workflow_uses():
    [schedule] = TRIGGERS["schedule"]
    minute = schedule["cron"].split()[0]
    for path in (ROOT / ".github" / "workflows").glob("*.yml"):
        if path.name == PATH.name:
            continue
        for cron in re.findall(r'cron:\s*"([^"]+)"', path.read_text()):
            assert cron.split()[0] != minute, f"{path.name} runs at minute {minute} too"


def test_the_image_is_pinned_by_tag_and_digest():
    assert re.fullmatch(
        r"semgrep/semgrep:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", JOB["container"]["image"]
    )
    assert "docker run" not in scan()["run"]


def test_it_sends_no_metrics_and_names_its_rule_packs():
    assert "--metrics=off" in words()
    assert option_values("--config") == PACKS
    assert "auto" not in words()


def test_the_scan_never_fails_on_findings_and_writes_sarif():
    command = words()
    assert command[:2] == ["semgrep", "scan"]
    assert "--error" not in command
    assert "--severity" not in command
    assert command[-3:] == ["${excluded[@]}", "$@", "."]
    assert scan()["run"] == "scripts/scanners/semgrep --sarif --output semgrep.sarif"
    assert "continue-on-error" not in scan()


def test_the_upload_takes_the_scan_output_in_its_own_category():
    assert upload()["with"]["sarif_file"] == "semgrep.sarif"
    assert upload()["with"]["category"] == "semgrep"


def test_only_the_job_may_write_to_code_scanning():
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert JOB["permissions"] == {"contents": "read", "security-events": "write"}


def test_a_pull_request_from_a_fork_skips_the_upload():
    assert upload()["if"] == (
        "github.event_name != 'pull_request'"
        " || github.event.pull_request.head.repo.full_name == github.repository"
    )


def test_every_excluded_rule_has_a_comment_line_above_it():
    lines = SCRIPT.splitlines()
    excluded = [i for i, line in enumerate(lines) if "--exclude-rule" in line]
    assert excluded
    for i in excluded:
        assert re.fullmatch(r"--exclude-rule [\w.-]+", lines[i].strip()), lines[i]
        assert lines[i - 1].strip().startswith("#"), f"no comment above {lines[i].strip()}"


def test_the_ignore_file_leaves_out_the_tests_and_the_docs():
    ignored = (ROOT / ".semgrepignore").read_text().splitlines()
    for path in ("/backend/tests/", "/demo/tests/", "/docs/", "*.test.ts", "*.test.tsx"):
        assert path in ignored
