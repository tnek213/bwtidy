"""The dependency patches of the repo and their list in dev/patches.md.

A patch raises a dependency that its parent or the base image holds back at a version with a
security flaw. backend/tests/repo/test_patches.py checks the list against the patches and the lock
files, scripts/debian-patches checks the Debian packages against the base images.
"""

import json
import re
import tomllib
from datetime import date
from pathlib import Path
from typing import NamedTuple

from devlib.locks import NPM_PROJECTS
from devlib.paths import ROOT

LIST = Path("dev") / "patches.md"
DOCKERFILES = (Path("Dockerfile"), Path("demo") / "Dockerfile", Path("demo") / "edge/Dockerfile")
UV_PROJECTS = (Path("backend"), Path("demo"))
UV_KEYS = ("override-dependencies", "constraint-dependencies")
HEADER = ["Package", "Where", "Why", "Added", "Remove when"]


class Patch(NamedTuple):
    """One patched package: the file that patches it and the version it states ("" for Debian)."""

    where: str
    package: str
    version: str


class Row(NamedTuple):
    """One package of a row of the list, with the first fixed version of its last cell."""

    patch: Patch
    fixed: str


class DebianPatch(NamedTuple):
    """A package that a Dockerfile upgrades, with the image its stage starts from."""

    where: str
    package: str
    image: str


def read_list(root: Path = ROOT) -> tuple[list[Row], list[str]]:
    """The rows of the list, one per package, and what is wrong with their form."""
    lines = [line for line in (root / LIST).read_text().splitlines() if line.startswith("|")]
    table = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]
    if not table or table[0] != HEADER:
        return [], [f"{LIST} needs one table with the columns {', '.join(HEADER)}"]
    rows: list[Row] = []
    problems: list[str] = []
    for cells in table[2:]:
        name = f"{LIST}, {cells[0]}"
        if len(cells) != len(HEADER):
            problems.append(f"{name}: {len(cells)} cells instead of {len(HEADER)}")
            continue
        package, where, why, added, remove = cells
        packages = re.findall(r"`([^`]+)`", package)
        files = re.findall(r"`([^`]+)`", where)
        versions = [v for v in re.findall(r"`([^`]+)`", remove) if re.match(r"\d", v)]
        if not packages or len(files) != 1:
            problems.append(f"{name}: name the packages and the one file in backticks")
            continue
        if not versions:
            problems.append(f"{name}: Remove when needs the first fixed version in backticks")
            continue
        if "](https://" not in why:
            problems.append(f"{name}: Why needs a link to the advisory")
        try:
            date.fromisoformat(added)
        except ValueError:
            problems.append(f"{name}: Added is no date (YYYY-MM-DD): {added}")
        version = package.rpartition("`")[2].strip()
        rows += [Row(Patch(files[0], each, version), versions[-1]) for each in packages]
    return rows, problems


def stage_images(text: str) -> list[tuple[str, str]]:
    """Each stage of a Dockerfile as its own lines and the image it starts from in the end."""
    images: dict[str, str] = {}
    stages = []
    for part in re.split(r"(?m)^(?=FROM )", text)[1:]:
        words = part.split("\n", 1)[0].split()
        base = images.get(words[1], words[1])
        if len(words) > 3 and words[2].upper() == "AS":
            images[words[3]] = base
        stages.append((part, base))
    return stages


def debian_patches(root: Path = ROOT) -> list[DebianPatch]:
    found = []
    for path in DOCKERFILES:
        for stage, image in stage_images((root / path).read_text()):
            code = re.sub(r"(?m)^\s*#.*\n", "", stage).replace("\\\n", " ")
            for command in re.split(r"&&|\|\||;|\n", code):
                words = command.split()
                if "--only-upgrade" in words and "install" in words:
                    names = [w for w in words[words.index("install") + 1 :] if w[0] != "-"]
                    found += [DebianPatch(path.as_posix(), name, image) for name in names]
    return found


def uv_patches(root: Path = ROOT) -> list[Patch]:
    found = []
    for project in UV_PROJECTS:
        path = project / "pyproject.toml"
        settings = tomllib.loads((root / path).read_text()).get("tool", {}).get("uv", {})
        for entry in (entry for key in UV_KEYS for entry in settings.get(key, [])):
            match = re.match(r"\s*([A-Za-z0-9._-]+)\s*(?:\[[^]]*\])?\s*([^;]*)", entry)
            if match is None:
                raise ValueError(f"{path}: cannot read {entry!r} under [tool.uv]")
            found.append(Patch(path.as_posix(), match[1], match[2].strip()))
    return found


def npm_patches(root: Path = ROOT) -> list[Patch]:
    found = []
    for project in NPM_PROJECTS:
        path = project / "package.json"
        overrides = json.loads((root / path).read_text()).get("overrides", {})
        for package, version in overrides.items():
            if not isinstance(version, str):
                raise ValueError(f"{path}: the override of {package} is nested, which {LIST} lacks")
            found.append(Patch(path.as_posix(), package, version))
    return found


def patches(root: Path = ROOT) -> list[Patch]:
    """Every patch of the repo, as its file states it."""
    debian = [Patch(p.where, p.package, "") for p in debian_patches(root)]
    return [*npm_patches(root), *uv_patches(root), *debian]


def list_problems(root: Path = ROOT) -> list[str]:
    """Rows of the wrong form, patches without a row and rows without a patch."""
    rows, problems = read_list(root)
    listed = [row.patch for row in rows]
    found = patches(root)
    for patch in found:
        if patch not in listed:
            problems.append(f"{show(patch)} has no row in {LIST} with that version")
    for patch in listed:
        if patch not in found:
            problems.append(f"{LIST} lists {show(patch)}, which is no patch there. Remove the row")
        if listed.count(patch) > 1:
            problems.append(f"{LIST} lists {show(patch)} more than once")
    return problems


def show(patch: Patch) -> str:
    return f"{patch.package} {patch.version}".strip() + f" in {patch.where}"


def release(version: str) -> tuple[int, ...]:
    """The numbers of a version without trailing zeros, its pre-release or build part left out."""
    match = re.match(r"\d+(?:\.\d+)*", version)
    if match is None:
        raise ValueError(f"no version: {version!r}")
    numbers = [int(n) for n in match[0].split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def lowest(wanted: str) -> tuple[int, ...]:
    """The lowest version an npm range takes, (0,) when it has no lower bound."""
    bounds = []
    for part in wanted.split("||"):
        match = re.match(r"\s*(?:\^|~|>=|=|v)?\s*(\d+(?:\.\d+)*)", part)
        bounds.append(release(match[1]) if match else (0,))
    return min(bounds)


def npm_problems(root: Path = ROOT) -> list[str]:
    """Overrides whose lock file lacks the fix, and overrides that nothing needs any more."""
    problems = []
    for row in read_list(root)[0]:
        patch = row.patch
        if Path(patch.where).name != "package.json":
            continue
        fixed = release(row.fixed)
        lock = json.loads((root / patch.where).with_name("package-lock.json").read_text())
        wanted = {}
        for path, entry in lock["packages"].items():
            name = path.rpartition("node_modules/")[2]
            if name == patch.package and release(entry["version"]) < fixed:
                problems.append(f"{show(patch)}: the lock file holds {entry['version']}")
            asked = {**entry.get("optionalDependencies", {}), **entry.get("dependencies", {})}
            if patch.package in asked:
                wanted[name] = asked[patch.package]
        if not wanted:
            problems.append(f"{show(patch)}: no package asks for it any more. Remove the patch")
        elif all(lowest(each) >= fixed for each in wanted.values()):
            parents = ", ".join(f"{name} asks for {each}" for name, each in wanted.items())
            problems.append(f"{show(patch)} is no longer needed, {parents}. Remove the patch")
    return problems


def uv_problems(root: Path = ROOT) -> list[str]:
    """Python patches whose lock file holds a version older than the fix."""
    problems = []
    for row in read_list(root)[0]:
        patch = row.patch
        if Path(patch.where).name != "pyproject.toml":
            continue
        lock = tomllib.loads((root / patch.where).with_name("uv.lock").read_text())
        name = re.sub(r"[-_.]+", "-", patch.package).lower()
        for package in lock["package"]:
            if package["name"] == name and release(package["version"]) < release(row.fixed):
                problems.append(f"{show(patch)}: the lock file holds {package['version']}")
    return problems
