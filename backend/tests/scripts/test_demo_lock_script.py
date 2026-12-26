from pathlib import Path

import pytest
from devlib import locks


def lock(*packages: tuple[str, str]) -> str:
    return "version = 1\n" + "".join(
        f'\n[[package]]\nname = "{name}"\nversion = "{version}"\n' for name, version in packages
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for folder in ("backend", "demo"):
        (tmp_path / folder).mkdir()
    return tmp_path


def write(repo: Path, backend: str, demo: str) -> None:
    (repo / "backend" / "uv.lock").write_text(backend)
    (repo / "demo" / "uv.lock").write_text(demo)


def test_drift_names_each_shared_package_at_another_version(repo):
    write(
        repo,
        lock(("fastapi", "0.168.1"), ("playwright", "1.66.0"), ("rich", "14.0.0")),
        lock(("fastapi", "0.165.0"), ("playwright", "1.66.0"), ("pytest", "9.0.1")),
    )

    assert locks.uv_lock_drift(repo) == [("fastapi", "0.168.1", "0.165.0")]


def test_drift_leaves_out_the_projects_of_the_repo(repo):
    write(
        repo,
        lock(("bwtidy", "0.1.10")),
        lock(("bwtidy", "0.1.9"), ("bwtidy-demo", "0.1.0")),
    )

    assert locks.uv_lock_drift(repo) == []


def test_lock_demo_pins_what_drifted_at_the_backends_version(repo, monkeypatch):
    write(repo, lock(("fastapi", "0.168.1"), ("uvicorn", "0.58.0")), "")
    calls: list[list[str]] = []

    def run(command, cwd, check):
        calls.append(command)
        if "--upgrade-package" in command:
            demo = lock(("fastapi", "0.168.1"), ("uvicorn", "0.58.0"))
        else:
            demo = lock(("fastapi", "0.165.0"), ("uvicorn", "0.58.0"))
        (cwd / "uv.lock").write_text(demo)

    monkeypatch.setattr(locks.subprocess, "run", run)

    assert locks.lock_demo(repo) == []
    assert calls == [
        ["uv", "lock", "--quiet"],
        ["uv", "lock", "--quiet", "--upgrade-package", "fastapi==0.168.1"],
    ]


def test_check_exits_1_naming_the_drift(repo, monkeypatch, capsys, load_script):
    write(repo, lock(("uvicorn", "0.58.0")), lock(("uvicorn", "0.55.0")))
    script = load_script("demo-lock")
    monkeypatch.setattr(script, "uv_lock_drift", lambda: locks.uv_lock_drift(repo))

    assert script.main(["--check"]) == 1
    assert "uvicorn: backend 0.58.0, demo 0.55.0" in capsys.readouterr().err


def test_lock_demo_pins_again_what_a_pin_brought_in(repo, monkeypatch):
    write(repo, lock(("fastapi", "0.168.1"), ("starlette", "1.2.0")), "")
    demos = iter(
        [
            lock(("fastapi", "0.165.0")),
            lock(("fastapi", "0.168.1"), ("starlette", "1.3.0")),
            lock(("fastapi", "0.168.1"), ("starlette", "1.2.0")),
        ]
    )
    calls: list[list[str]] = []

    def run(command, cwd, check):
        calls.append(command)
        (cwd / "uv.lock").write_text(next(demos))

    monkeypatch.setattr(locks.subprocess, "run", run)

    assert locks.lock_demo(repo) == []
    assert calls[1:] == [
        ["uv", "lock", "--quiet", "--upgrade-package", "fastapi==0.168.1"],
        ["uv", "lock", "--quiet", "--upgrade-package", "starlette==1.2.0"],
    ]


def test_lock_demo_stops_when_a_pin_changes_nothing(repo, monkeypatch):
    write(repo, lock(("fastapi", "0.168.1")), "")

    def run(command, cwd, check):
        (cwd / "uv.lock").write_text(lock(("fastapi", "0.165.0")))

    monkeypatch.setattr(locks.subprocess, "run", run)

    assert locks.lock_demo(repo) == [("fastapi", "0.168.1", "0.165.0")]
