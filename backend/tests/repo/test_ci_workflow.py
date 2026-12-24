"""What .github/workflows/ci.yml does so that its required check ci tells the truth."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = yaml.safe_load((WORKFLOWS / "ci.yml").read_text())
JOBS = WORKFLOW["jobs"]


def test_the_runs_of_a_pull_request_never_cancel_each_other():
    group = WORKFLOW["concurrency"]["group"]
    assert group == "ci-${{ github.event_name == 'pull_request' && github.run_id || github.ref }}"


def test_the_required_job_needs_every_group_and_is_never_skipped():
    ## GitHub counts a skipped required job as passed
    assert set(JOBS["ci"]["needs"]) == set(JOBS) - {"ci"}
    assert JOBS["ci"]["if"] == "${{ always() }}"


def test_the_release_note_check_reads_the_labels_of_now():
    [step] = [step for step in JOBS["ci"]["steps"] if "check-pr" in step.get("run", "")]
    assert "gh api" in step["run"]
    assert "labels" not in str(step["env"])


def test_the_release_note_check_has_a_checkout_when_a_group_fails():
    steps = JOBS["ci"]["steps"]
    checkout = next(
        index
        for index, step in enumerate(steps)
        if step.get("uses", "").startswith("actions/checkout@")
    )
    setup_uv = next(
        index
        for index, step in enumerate(steps)
        if step.get("uses", "").startswith("astral-sh/setup-uv@")
    )
    group_results = next(
        index for index, step in enumerate(steps) if step.get("name") == "Check the group results"
    )
    release_note = next(
        index for index, step in enumerate(steps) if step.get("name") == "Check the release note"
    )
    assert checkout < group_results
    assert checkout < release_note
    assert setup_uv < group_results
    assert setup_uv < release_note
    assert steps[release_note]["if"] == "${{ !cancelled() && github.event_name == 'pull_request' }}"


def test_the_required_job_gates_on_the_read_only_scanners():
    assert "scanners" in JOBS["ci"]["needs"]
    job = JOBS["scanners"]
    assert job.get("permissions", WORKFLOW["permissions"]) == {"contents": "read"}
    assert "if" not in job
    assert "continue-on-error" not in job
    for step in job["steps"]:
        assert "continue-on-error" not in step
        assert "if" not in step


def test_the_scanners_use_the_reporting_jobs_pins_and_fail_on_high_findings():
    semgrep = yaml.safe_load((WORKFLOWS / "semgrep.yml").read_text())["jobs"]["scan"]
    trivy = yaml.safe_load((WORKFLOWS / "trivy-config.yml").read_text())["jobs"]["scan"]
    job = JOBS["scanners"]
    assert job["container"]["image"] == semgrep["container"]["image"]
    assert job["env"] == trivy["env"]
    checkout, install, code, dockerfiles = job["steps"]
    assert checkout == semgrep["steps"][0] == trivy["steps"][0]
    assert install == trivy["steps"][1]
    assert code["run"] == "scripts/scanners/semgrep --severity ERROR --error"
    assert dockerfiles["run"] == (
        "trivy config --ignorefile .trivyignore.yaml --severity HIGH,CRITICAL --exit-code 1 ."
    )
