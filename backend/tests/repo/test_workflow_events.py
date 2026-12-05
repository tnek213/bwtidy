"""Rules on the events that start the workflows in .github/workflows."""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"
FILES = sorted(WORKFLOWS.glob("*.yml"))
LOADED = {path.name: yaml.safe_load(path.read_text()) for path in FILES}


def events(workflow: dict) -> dict:
    ## YAML 1.1 reads the key on as true
    on = workflow[True]
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return dict.fromkeys(on)
    return on


@pytest.mark.parametrize("name", LOADED)
def test_no_workflow_uses_pull_request_target(name):
    ## GitHub blocks it on public repos by default, so such a run fails at startup
    assert "pull_request_target" not in events(LOADED[name])


@pytest.mark.parametrize("name", LOADED)
def test_workflow_run_names_a_workflow_of_the_repo(name):
    names = {workflow["name"] for workflow in LOADED.values()}
    trigger = events(LOADED[name]).get("workflow_run") or {}
    for workflow in trigger.get("workflows", []):
        assert workflow in names, f"{name} waits for '{workflow}', which no workflow is named"
