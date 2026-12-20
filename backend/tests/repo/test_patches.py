"""The security patches of dependencies: dev/patches.md lists each one and each is still needed.

scripts/debian-patches checks in CI whether the base images already have the Debian fixes.
"""

import json
from pathlib import Path

import pytest
from devlib import patches
from devlib.locks import NPM_PROJECTS

CLI = Path("docker") / "bitwarden-cli"
DOCKERFILE = """FROM python:3@sha256:abc AS python
FROM python AS app
## not a patch: --only-upgrade install curl
RUN apt-get update \\
    && apt-get install -y --no-install-recommends libatomic1 \\
    && apt-get install -y --only-upgrade passwd \\
        login.defs \\
    && rm -rf /var/lib/apt/lists/*
"""
MULTER = (
    "| `multer` 2.5.0 | `docker/bitwarden-cli/package.json` "
    "| Stops ([a](https://a.example)) | 2026-12-12 | The CLI asks for `2.5.0` or later |"
)
SHADOW = (
    "| `passwd`, `login.defs` | `Dockerfile` "
    "| Root ([a](https://a.example)) | 2026-12-04 | The base image has `1:4.17` or later |"
)


def write_list(root: Path, *rows: str) -> None:
    (root / "dev").mkdir(exist_ok=True)
    head = "| " + " | ".join(patches.HEADER) + " |\n" + "| --- " * 5 + "|\n"
    (root / patches.LIST).write_text(head + "\n".join(rows) + "\n")


def write_cli(root: Path, locked: str, wanted: dict[str, str], overrides: dict) -> None:
    (root / CLI / "package.json").write_text(json.dumps({"overrides": overrides}))
    packages = {
        "": {},
        "node_modules/multer": {"version": locked},
        "node_modules/@bitwarden/cli": {"version": "1.0.0", "dependencies": wanted},
    }
    (root / CLI / "package-lock.json").write_text(json.dumps({"packages": packages}))


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for path in patches.DOCKERFILES:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("FROM nginx:1\n")
    (tmp_path / "Dockerfile").write_text(DOCKERFILE)
    for project in NPM_PROJECTS:
        (tmp_path / project).mkdir(parents=True, exist_ok=True)
        (tmp_path / project / "package.json").write_text("{}")
    for project in patches.UV_PROJECTS:
        (tmp_path / project).mkdir(exist_ok=True)
        (tmp_path / project / "pyproject.toml").write_text("")
    write_cli(tmp_path, "2.5.0", {"multer": "2.4.0"}, {"multer": "2.5.0"})
    write_list(tmp_path, MULTER, SHADOW)
    return tmp_path


def test_the_list_holds_every_patch_of_the_repo_and_no_other():
    assert patches.list_problems() == []


def test_every_npm_override_of_the_repo_works_and_is_still_needed():
    assert patches.npm_problems() == []


def test_the_lock_files_of_the_repo_hold_the_python_fixes():
    assert patches.uv_problems() == []


def test_a_complete_list_passes(repo):
    assert patches.list_problems(repo) == []
    assert patches.npm_problems(repo) == []


def test_the_debian_packages_come_with_the_image_their_stage_starts_from(repo):
    image = "python:3@sha256:abc"
    assert patches.debian_patches(repo) == [
        patches.DebianPatch("Dockerfile", "passwd", image),
        patches.DebianPatch("Dockerfile", "login.defs", image),
    ]


def test_a_patch_without_a_row_and_a_row_without_a_patch_are_named(repo):
    write_list(repo, SHADOW, MULTER.replace("multer", "tmp"))
    missing, extra = patches.list_problems(repo)
    assert missing.startswith("multer 2.5.0 in docker/bitwarden-cli/package.json has no row")
    assert "lists tmp 2.5.0 in docker/bitwarden-cli/package.json, which is no patch" in extra


def test_a_row_with_another_version_than_the_patch_is_named(repo):
    write_list(repo, SHADOW, MULTER.replace("` 2.5.0", "` 2.4.9"))
    assert len(patches.list_problems(repo)) == 2


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("2026-12-12", "12 December", "Added is no date"),
        ("[a](https://a.example)", "a", "Why needs a link"),
        ("`2.5.0` or", "2.5.0 or", "Remove when needs the first fixed version"),
        ("`docker/bitwarden-cli/package.json`", "the CLI", "the one file in backticks"),
    ],
)
def test_a_row_of_the_wrong_form_is_named(repo, old, new, problem):
    write_list(repo, SHADOW, MULTER.replace(old, new))
    assert any(problem in each for each in patches.list_problems(repo))


def test_a_python_patch_needs_a_row_and_a_fixed_version_in_the_lock_file(repo):
    setting = "[tool.uv]\noverride-dependencies = [\"Foo_Bar>=1.2; python_version > '3'\"]\n"
    (repo / "demo" / "pyproject.toml").write_text(setting)
    (repo / "demo" / "uv.lock").write_text('[[package]]\nname = "foo-bar"\nversion = "1.1.9"\n')
    [problem] = patches.list_problems(repo)
    assert problem.startswith("Foo_Bar >=1.2 in demo/pyproject.toml has no row")
    row = MULTER.replace("`multer` 2.5.0", "`Foo_Bar` >=1.2").replace("`2.5.0`", "`1.2`")
    row = row.replace("docker/bitwarden-cli/package.json", "demo/pyproject.toml")
    write_list(repo, SHADOW, MULTER, row)
    assert patches.list_problems(repo) == []
    [problem] = patches.uv_problems(repo)
    assert problem.endswith("the lock file holds 1.1.9")


def test_an_override_goes_once_every_parent_asks_for_a_fixed_version(repo):
    write_cli(repo, "2.5.0", {"multer": "^2.5.0"}, {"multer": "2.5.0"})
    [problem] = patches.npm_problems(repo)
    assert "is no longer needed, @bitwarden/cli asks for ^2.5.0" in problem


def test_an_override_goes_once_no_package_asks_for_it(repo):
    write_cli(repo, "2.5.0", {}, {"multer": "2.5.0"})
    [problem] = patches.npm_problems(repo)
    assert "no package asks for it any more" in problem


def test_a_lock_file_without_the_fix_is_named(repo):
    write_cli(repo, "2.4.0", {"multer": "2.4.0"}, {"multer": "2.5.0"})
    [problem] = patches.npm_problems(repo)
    assert problem.endswith("the lock file holds 2.4.0")


def test_a_nested_override_is_refused(repo):
    write_cli(repo, "2.5.0", {}, {"inquirer": {"tmp": "0.2.7"}})
    with pytest.raises(ValueError, match="the override of inquirer is nested"):
        patches.npm_patches(repo)


@pytest.mark.parametrize(
    ("wanted", "version"),
    [
        ("2.4.0", (2, 4)),
        ("^0.0.33", (0, 0, 33)),
        (">=1.2.3 <3", (1, 2, 3)),
        ("^3.0.0 || ^1.1.0", (1, 1)),
        ("~2", (2,)),
        ("<3", (0,)),
        ("*", (0,)),
    ],
)
def test_the_lowest_version_of_an_npm_range(wanted, version):
    assert patches.lowest(wanted) == version
