import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from devlib.paths import ROOT

PROBE = "import bwtidy; print(getattr(bwtidy, 'PROBE', 'missing'))"


def locked_sync(demo: Path) -> None:
    """Sync the demo as scripts/ci does, with only the backend installed from the lock."""
    lock = tomllib.loads((demo / "uv.lock").read_text())
    others = [p["name"] for p in lock["package"] if p["name"] not in {"bwtidy", "bwtidy-demo"}]
    skipped = [arg for name in others for arg in ("--no-install-package", name)]
    subprocess.run(
        ["uv", "sync", "--locked", "--quiet", "--no-dev", "--no-install-project", *skipped],
        cwd=demo,
        env=uv_env(),
        check=True,
    )


def uv_env() -> dict[str, str]:
    ## the outer uv run names the backend's venv, which the copy must not touch
    outer = {"VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"}
    env = {k: v for k, v in os.environ.items() if k not in outer}
    return {**env, "UV_PYTHON": sys.executable, "UV_PYTHON_DOWNLOADS": "never"}


def probe(demo: Path) -> str:
    python = demo / ".venv" / "bin" / "python"
    result = subprocess.run(
        [str(python), "-I", "-c", PROBE], cwd=demo, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def test_the_demo_sees_a_backend_edit_after_the_next_locked_sync(tmp_path):
    demo = tmp_path / "demo"
    backend = tmp_path / "backend"
    demo.mkdir()
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy(ROOT / "demo" / name, demo / name)
    package = backend / "src" / "bwtidy"
    package.mkdir(parents=True)
    shutil.copy(ROOT / "backend" / "pyproject.toml", backend / "pyproject.toml")
    init = package / "__init__.py"
    init.write_text('"""bwtidy"""\n')
    locked_sync(demo)
    assert probe(demo) == "missing"

    version = (backend / "pyproject.toml").read_bytes()
    init.write_text('"""bwtidy"""\nPROBE = "edited"\n')
    locked_sync(demo)

    assert (backend / "pyproject.toml").read_bytes() == version
    assert probe(demo) == "edited"
