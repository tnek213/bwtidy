"""What .github/workflows/trivy-config.yml checks: the Dockerfiles, with a known Trivy binary."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "trivy-config.yml").read_text())
## YAML 1.1 reads the key on as true
TRIGGERS = WORKFLOW[True]
JOB = WORKFLOW["jobs"]["scan"]
STEPS = JOB["steps"]
PATHS = ["**/Dockerfile", ".trivyignore.yaml", ".github/workflows/trivy-config.yml"]


def step_running(command: str) -> int:
    return next(i for i, step in enumerate(STEPS) if command in step.get("run", ""))


def upload() -> dict:
    return next(step for step in STEPS if "upload-sarif" in step.get("uses", ""))


def scan() -> dict:
    return STEPS[step_running("trivy config")]


def test_it_runs_on_a_change_to_a_dockerfile_weekly_and_on_demand():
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
        if path.name == "trivy-config.yml":
            continue
        for cron in re.findall(r'cron:\s*"([^"]+)"', path.read_text()):
            assert cron.split()[0] != minute, f"{path.name} runs at minute {minute} too"


def test_the_version_and_its_sha256_are_in_the_workflow():
    assert re.fullmatch(r"\d+\.\d+\.\d+", str(JOB["env"]["TRIVY_VERSION"]))
    assert re.fullmatch(r"[0-9a-f]{64}", JOB["env"]["TRIVY_SHA256"])


def test_the_tarball_is_checked_with_sha256sum_before_trivy_runs():
    install = STEPS[step_running("sha256sum -c")]
    script = install["run"]
    assert "$TRIVY_SHA256" in script
    assert "trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz" in script
    assert script.index("sha256sum -c") < script.index("tar -xzf")
    assert step_running("sha256sum -c") < step_running("trivy config")


def test_the_scan_never_fails_on_findings_and_writes_sarif():
    command = scan()["run"].split()
    assert command[:2] == ["trivy", "config"]
    assert command[command.index("--exit-code") + 1] == "0"
    assert command[command.index("--format") + 1] == "sarif"
    assert command[command.index("--ignorefile") + 1] == ".trivyignore.yaml"
    assert "continue-on-error" not in scan()


def test_the_upload_takes_the_scan_output_in_its_own_category():
    command = scan()["run"].split()
    assert upload()["with"]["sarif_file"] == command[command.index("--output") + 1]
    assert upload()["with"]["category"] == "trivy-config"


def test_only_the_job_may_write_to_code_scanning():
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert JOB["permissions"] == {"contents": "read", "security-events": "write"}


def test_a_pull_request_from_a_fork_skips_the_upload():
    assert upload()["if"] == (
        "github.event_name != 'pull_request'"
        " || github.event.pull_request.head.repo.full_name == github.repository"
    )


def test_the_ignore_file_says_why_for_every_entry():
    ignores = yaml.safe_load((ROOT / ".trivyignore.yaml").read_text())
    assert ignores["misconfigurations"]
    for entry in ignores["misconfigurations"]:
        assert entry["id"]
        assert entry["paths"]
        for path in entry["paths"]:
            assert (ROOT / path).is_file(), f"{path} is no file of the repo"
        assert entry["statement"].strip()
