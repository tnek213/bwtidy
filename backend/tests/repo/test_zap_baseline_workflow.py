"""What .github/workflows/zap-baseline.yml does: the ZAP baseline of the demo, reports only."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "zap-baseline.yml").read_text())
## YAML 1.1 reads the key on as true
TRIGGERS = WORKFLOW[True]
JOB = WORKFLOW["jobs"]["scan"]
STEPS = JOB["steps"]
RULES = ROOT / ".zap" / "rules.tsv"


def step_running(text: str) -> tuple[int, dict]:
    return next((i, step) for i, step in enumerate(STEPS) if text in step.get("run", ""))


def baseline() -> dict:
    return step_running("zap-baseline.py")[1]


def test_it_runs_weekly_on_demand_and_on_a_change_to_the_rules_or_itself():
    assert set(TRIGGERS) == {"schedule", "pull_request", "workflow_dispatch"}
    [schedule] = TRIGGERS["schedule"]
    _, _, day, month, weekday = schedule["cron"].split()
    assert (day, month) == ("*", "*")
    assert weekday != "*"
    assert TRIGGERS["pull_request"]["paths"] == [".zap/**", ".github/workflows/zap-baseline.yml"]


def test_its_schedule_minute_is_no_other_workflows():
    minute = TRIGGERS["schedule"][0]["cron"].split()[0]
    for path in (ROOT / ".github" / "workflows").glob("*.yml"):
        if path.name == "zap-baseline.yml":
            continue
        other = yaml.safe_load(path.read_text())[True]
        for entry in other.get("schedule", []) if isinstance(other, dict) else []:
            assert entry["cron"].split()[0] != minute, path.name


def test_it_is_bounded_and_one_run_per_ref():
    assert JOB["timeout-minutes"] == 60
    assert "github.ref" in WORKFLOW["concurrency"]["group"]


def test_it_writes_nothing():
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert "permissions" not in JOB


def test_the_image_is_pinned_by_tag_and_digest():
    image = baseline()["env"]["ZAP_IMAGE"]
    assert re.fullmatch(r"zaproxy/zap-stable:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", image)
    assert '"$ZAP_IMAGE"' in baseline()["run"]


def test_the_baseline_scans_the_demo_with_the_rules_file_and_ignores_only_warnings():
    run = baseline()["run"]
    assert "cp .zap/rules.tsv" in run
    assert "--network host" in run
    assert '-t "$(scripts/demo-stack url)"' in run
    assert re.search(r"-c rules\.tsv\b", run)
    assert re.search(r"(^|\s)-I(\s|$)", run)
    assert "-J zap-report.json" in run
    assert "-r zap-report.html" in run


def test_the_stack_comes_up_before_the_scan():
    up, _ = step_running("scripts/demo-stack up")
    scan, _ = step_running("zap-baseline.py")
    assert up < scan


def test_the_reports_are_uploaded_on_every_outcome():
    upload = next(step for step in STEPS if "upload-artifact" in step.get("uses", ""))
    assert upload["if"] == "${{ always() }}"
    paths = upload["with"]["path"].splitlines()
    assert {Path(path).name for path in paths} == {"zap-report.html", "zap-report.json"}


def test_the_stack_comes_down_on_every_outcome_after_the_scan():
    down, step = step_running("scripts/demo-stack down")
    scan, _ = step_running("zap-baseline.py")
    assert step["if"] == "${{ always() }}"
    assert down > scan


def test_it_uploads_no_sarif():
    ## the baseline script has no option for the reports add-on's SARIF template
    assert not any("upload-sarif" in step.get("uses", "") for step in STEPS)


def test_every_ignored_alert_says_why():
    lines = RULES.read_text().splitlines()
    for number, line in enumerate(lines):
        if line.startswith("#") or not line.strip():
            continue
        alert, level, name = line.split("\t")
        assert alert.isdigit(), line
        assert level in {"IGNORE", "INFO", "WARN", "FAIL"}, line
        assert name.startswith("(") and name.endswith(")"), line
        if level == "IGNORE":
            assert number > 0 and lines[number - 1].startswith("# "), line


def test_a_failure_shows_the_stacks_logs_before_it_comes_down():
    logs, step = step_running("scripts/demo-stack compose logs")
    down, _ = step_running("scripts/demo-stack down")
    assert step["if"] == "${{ failure() }}"
    assert logs < down
