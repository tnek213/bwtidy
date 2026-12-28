"""What .github/workflows/coverage.yml does: scripts/coverage on main and every pull request."""

import re

import yaml
from devlib.paths import ROOT

WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "coverage.yml").read_text())
## YAML 1.1 reads the key on as true
TRIGGERS = WORKFLOW[True]
STEPS = WORKFLOW["jobs"]["coverage"]["steps"]


def test_it_runs_on_every_push_to_main_every_pull_request_and_on_demand():
    assert set(TRIGGERS) == {"push", "pull_request", "workflow_dispatch"}
    assert TRIGGERS["push"] == {"branches": ["main"]}
    ## no paths filter, so every pull request is measured
    assert not (TRIGGERS["pull_request"] or {}).get("paths")


def test_it_runs_scripts_coverage():
    assert [step["run"] for step in STEPS if "run" in step][-1] == "scripts/coverage"


def test_every_action_is_pinned_by_a_full_commit_sha():
    uses = [step["uses"] for step in STEPS if "uses" in step]
    assert uses
    for action in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", action), action


def test_it_reads_the_repo_and_nothing_more():
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert "permissions" not in WORKFLOW["jobs"]["coverage"]
