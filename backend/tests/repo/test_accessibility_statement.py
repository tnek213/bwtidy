"""The accessibility statement in ACCESSIBILITY.md, its copy on the docs site and the issue form
that reports a barrier."""

import re
import tomllib

import yaml
from devlib.paths import ROOT

TEMPLATES = ROOT / ".github" / "ISSUE_TEMPLATE"
FORM = yaml.safe_load((TEMPLATES / "accessibility.yml").read_text())
FIELDS = {item["id"]: item for item in FORM["body"] if "id" in item}
BUG_FORM = yaml.safe_load((TEMPLATES / "bug_report.yml").read_text())


def prose(text: str) -> str:
    ## the copies differ only in where their links point and so in how their lines wrap
    without_targets = re.sub(r"\]\([^)]*\)", "]()", text)
    return " ".join(without_targets.split())


def required(field_id: str) -> bool:
    return bool(FIELDS[field_id].get("validations", {}).get("required"))


def test_the_docs_page_says_what_the_statement_says():
    statement = (ROOT / "ACCESSIBILITY.md").read_text()
    page = (ROOT / "docs" / "accessibility.md").read_text()
    assert prose(page) == prose(statement)


def test_the_docs_page_is_in_the_nav_after_contributing():
    nav = tomllib.loads((ROOT / "zensical.toml").read_text())["project"]["nav"]
    contributors = next(entry["For contributors"] for entry in nav if "For contributors" in entry)
    assert contributors.index("accessibility.md") == contributors.index("contributing.md") + 1


def test_the_statement_and_the_contributing_page_link_the_form():
    link = "https://github.com/tnek213/bwtidy/issues/new?template=accessibility.yml"
    assert link in (ROOT / "ACCESSIBILITY.md").read_text()
    assert link in (ROOT / "docs" / "contributing.md").read_text()


def test_the_form_is_named_and_labelled_for_a_barrier():
    assert FORM["name"] == "Accessibility barrier"
    assert FORM["labels"] == ["accessibility", "needs-triage"]


def test_the_form_warns_about_vault_contents_like_the_bug_report():
    warning = BUG_FORM["body"][0]["attributes"]["value"].splitlines()[0]
    assert FORM["body"][0]["type"] == "markdown"
    assert FORM["body"][0]["attributes"]["value"].splitlines()[0] == warning


def test_the_form_asks_for_the_page_the_goal_and_the_barrier():
    assert {"version", "page", "goal", "barrier", "assistive-technology", "browser"} == set(FIELDS)
    assert all(required(field_id) for field_id in ("page", "goal", "barrier"))


def test_the_version_and_the_tools_are_optional():
    assert not any(
        required(field_id) for field_id in ("version", "assistive-technology", "browser")
    )
