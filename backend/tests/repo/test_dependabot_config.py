"""Guards the cooldown of Dependabot's version updates in .github/dependabot.yml.

Every entry states how long Dependabot waits after a release, so a new entry has to
choose its wait. GitHub ignores the semver keys outside npm and uv.
"""

import yaml
from devlib.paths import ROOT

# (package-ecosystem, directory) -> (default-days, semver-major-days or None)
DAYS = {
    ("uv", "/backend"): (7, 14),
    ("uv", "/demo"): (7, 14),
    ("npm", "/frontend"): (7, 14),
    ("npm", "/docker/bitwarden-cli"): (60, 60),
    ("npm", "/tools/markdownlint"): (7, 14),
    ("github-actions", "/"): (7, None),
    ("docker", "/"): (1, None),
    ("docker", "/demo"): (3, None),
    ("docker", "/demo/edge"): (3, None),
    ("docker-compose", "/"): (3, None),
}


def entries() -> list[dict]:
    config = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text())
    return config["updates"]


def key(entry: dict) -> tuple[str, str]:
    return entry["package-ecosystem"], entry["directory"]


def test_every_entry_has_a_cooldown_of_1_to_90_days():
    for entry in entries():
        days = entry.get("cooldown", {}).get("default-days")
        assert isinstance(days, int), key(entry)
        assert 1 <= days <= 90, key(entry)


def test_the_table_names_exactly_the_entries_of_the_file():
    keys = [key(entry) for entry in entries()]
    assert sorted(keys) == sorted(DAYS)


def test_each_entry_waits_the_days_decided_for_it():
    for entry in entries():
        cooldown = entry["cooldown"]
        default, major = DAYS[key(entry)]
        assert cooldown["default-days"] == default, key(entry)
        assert cooldown.get("semver-major-days") == major, key(entry)


def test_the_semver_keys_are_only_in_npm_and_uv_entries():
    for entry in entries():
        semver = [name for name in entry["cooldown"] if name.startswith("semver-")]
        if entry["package-ecosystem"] not in ("npm", "uv"):
            assert not semver, key(entry)


def test_no_cooldown_has_include_or_exclude():
    for entry in entries():
        assert not {"include", "exclude"} & set(entry["cooldown"]), key(entry)
