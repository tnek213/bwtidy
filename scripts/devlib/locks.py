"""The npm lock files: each lists what its package.json asks for, else npm ci refuses it.

scripts/ci runs npm ci in a fresh worktree and whenever the lock file of the frontend or of
tools/markdownlint differs from the one node_modules was installed from (a stamp file, see
npm_install_needed), so this check finds a package.json changed without npm install before a
build or the CI workflow does.
The backend and the demo need no such check: every uv call of the scripts runs with --locked,
which fails on a stale backend/uv.lock or demo/uv.lock.

demo/uv.lock locks every package it shares with backend/uv.lock at the backend's version
(lock_demo, uv_lock_drift). The demo image installs the demo's locked packages into the venv of
the bwtidy image it builds on, so a version that drifted would replace the backend's there, and
two Playwright versions would need two browser builds.
"""

import hashlib
import json
import subprocess
import tomllib
from pathlib import Path

from devlib.paths import ROOT

## the npm projects of the repo: the frontend, the image's Bitwarden CLI and markdownlint-cli2
NPM_PROJECTS = (Path("frontend"), Path("docker") / "bitwarden-cli", Path("tools") / "markdownlint")
FIELDS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


def npm_lock_mismatch(project: Path, root: Path = ROOT) -> str | None:
    """Why PROJECT/package-lock.json does not match PROJECT/package.json, else None."""
    package = json.loads((root / project / "package.json").read_text())
    lock_path = root / project / "package-lock.json"
    if not lock_path.exists():
        return f"{project.as_posix()}/package-lock.json is missing, run npm install in {project}"
    locked = json.loads(lock_path.read_text()).get("packages", {}).get("", {})
    stale = [field for field in FIELDS if package.get(field, {}) != locked.get(field, {})]
    if not stale:
        return None
    return (
        f"{project.as_posix()}/package-lock.json is out of date: its {', '.join(stale)} differ "
        f"from package.json, run npm install in {project.as_posix()}"
    )


def lock_mismatch(root: Path = ROOT) -> str | None:
    """Every npm lock file that does not match its package.json, one line each, else None."""
    problems = [npm_lock_mismatch(project, root) for project in NPM_PROJECTS]
    return "\n".join(p for p in problems if p) or None


## npm's hidden lockfile omits packages skipped for the platform, so it cannot be compared
STAMP = Path("node_modules") / ".bwtidy-lock-sha256"


def _lock_sha256(project: Path, root: Path) -> str:
    return hashlib.sha256((root / project / "package-lock.json").read_bytes()).hexdigest()


def npm_install_needed(project: Path, root: Path = ROOT) -> bool:
    """Whether npm ci must run: no node_modules, or no stamp of the current lock file."""
    stamp = root / project / STAMP
    if not stamp.is_file():
        return True
    return stamp.read_text().strip() != _lock_sha256(project, root)


def write_npm_stamp(project: Path, root: Path = ROOT) -> None:
    """Record the lock file PROJECT/node_modules was just installed from."""
    (root / project / STAMP).write_text(_lock_sha256(project, root) + "\n")


## --- the demo's lock against the backend's

BACKEND_LOCK = Path("backend") / "uv.lock"
DEMO_LOCK = Path("demo") / "uv.lock"
## the demo's own project and the backend it installs from its path, never from PyPI
OWN = {"bwtidy", "bwtidy-demo"}


def uv_lock_versions(text: str) -> dict[str, set[str]]:
    """Every package a uv.lock holds, by name, with the versions it locks."""
    found: dict[str, set[str]] = {}
    for package in tomllib.loads(text).get("package", []):
        found.setdefault(package["name"], set()).add(package["version"])
    return found


def uv_lock_drift(root: Path = ROOT) -> list[tuple[str, str, str]]:
    """The packages both lock files hold at other versions: (name, backend's, demo's)."""
    backend = uv_lock_versions((root / BACKEND_LOCK).read_text())
    demo = uv_lock_versions((root / DEMO_LOCK).read_text())
    return [
        (name, ", ".join(sorted(backend[name])), ", ".join(sorted(demo[name])))
        for name in sorted((set(backend) & set(demo)) - OWN)
        if backend[name] != demo[name]
    ]


def lock_demo(root: Path = ROOT) -> list[tuple[str, str, str]]:
    """uv lock in demo/, then each package that drifted at the backend's version, again while
    that changes the drift (a pin can bring in a package the demo did not lock before). Returns
    what still differs, which only a backend version the demo's ranges refuse can leave."""
    demo = root / "demo"
    subprocess.run(["uv", "lock", "--quiet"], cwd=demo, check=True)
    drift = uv_lock_drift(root)
    seen: list[list[tuple[str, str, str]]] = []
    while drift and drift not in seen:
        seen.append(drift)
        pins = [
            arg
            for name, backend, _ in drift
            if ", " not in backend
            for arg in ("--upgrade-package", f"{name}=={backend}")
        ]
        if not pins:
            break
        subprocess.run(["uv", "lock", "--quiet", *pins], cwd=demo, check=True)
        drift = uv_lock_drift(root)
    return drift
