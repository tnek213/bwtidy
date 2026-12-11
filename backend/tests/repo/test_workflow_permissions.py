"""Rules on the permissions of the workflows in .github/workflows."""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"
FILES = sorted(WORKFLOWS.glob("*.yml"))
LOADED = {path.name: yaml.safe_load(path.read_text()) for path in FILES}


@pytest.mark.parametrize("name", LOADED)
def test_workflow_declares_top_level_permissions(name):
    assert "permissions" in LOADED[name]


@pytest.mark.parametrize("name", LOADED)
def test_no_workflow_grants_write_at_the_top_level(name):
    ## Scorecard takes points off for it, so write permissions go on the job that needs them
    permissions = LOADED[name].get("permissions")
    assert permissions != "write-all"
    if isinstance(permissions, dict):
        writes = [scope for scope, level in permissions.items() if level == "write"]
        assert not writes, f"{name} grants write on the workflow: {writes}"
