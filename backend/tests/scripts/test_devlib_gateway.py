import shlex
import stat
import subprocess
from pathlib import Path

import pytest
from devlib import gateway, health

from bwtidy.gateway.settings import PASSED_ON


@pytest.fixture
def calls(monkeypatch):
    """The run_backend collaborators patched out, in the order they were called."""
    log = []
    monkeypatch.setattr(gateway, "stack_up", lambda stack: True)
    monkeypatch.setattr(
        gateway, "dev_vault_run", lambda stack, *args, **kwargs: log.append(("dev-vault", *args))
    )
    monkeypatch.setattr(gateway, "app_port", lambda stack, name: "9999")
    monkeypatch.setattr(gateway, "open_page", lambda url: log.append(("open", url)))
    monkeypatch.setattr(gateway, "sync_venv", lambda stack: log.append(("sync",)))
    monkeypatch.setattr(
        gateway, "signal_backend", lambda stack, signal, *names: log.append(("signal", signal))
    )
    monkeypatch.setattr(
        gateway, "stop_backend", lambda stack, backend, label: log.append(("stop", label))
    )
    return log


class Output:
    def join(self):
        pass


def start_fake(monkeypatch, log, wait):
    class Backend:
        def wait(self):
            return wait()

    backend = Backend()

    def start(stack):
        log.append(("start",))
        return backend, Output()

    monkeypatch.setattr(gateway, "start_logged_backend", start)
    monkeypatch.setattr(health, "wait_healthy", lambda *args: log.append(("answers",)))


def test_a_running_backend_is_verified_and_opened(monkeypatch, calls):
    monkeypatch.setattr(health, "healthy", lambda url: True)
    urls = []
    assert gateway.run_backend(1, urls.append) == 0
    assert urls == ["http://127.0.0.1:9999"]
    assert calls == [("dev-vault", "up"), ("open", "http://127.0.0.1:9999")]


def test_a_running_backend_is_not_opened_without_open_browser(monkeypatch, calls):
    monkeypatch.setattr(health, "healthy", lambda url: True)
    assert gateway.run_backend(1, open_browser=False) == 0
    assert ("open", "http://127.0.0.1:9999") not in calls


def test_a_failed_verify_signals_the_backend_that_runs(monkeypatch, calls):
    monkeypatch.setattr(health, "healthy", lambda url: True)

    def verify(url):
        raise SystemExit("wrong version")

    with pytest.raises(SystemExit, match="wrong version"):
        gateway.run_backend(1, verify)
    assert calls == [("dev-vault", "up"), ("signal", 15)]


def test_a_stack_that_is_not_up_gets_setup(monkeypatch, calls):
    monkeypatch.setattr(gateway, "stack_up", lambda stack: False)
    monkeypatch.setattr(health, "healthy", lambda url: True)
    gateway.run_backend(1, open_browser=False)
    assert calls == [("dev-vault", "up"), ("dev-vault", "setup")]


def test_a_started_backend_is_verified_opened_and_waited_for(monkeypatch, calls):
    monkeypatch.setattr(health, "healthy", lambda url: False)
    start_fake(monkeypatch, calls, lambda: 7)
    urls = []
    assert gateway.run_backend(1, urls.append) == 7
    assert urls == ["http://127.0.0.1:9999"]
    assert calls == [
        ("dev-vault", "up"),
        ("sync",),
        ("start",),
        ("answers",),
        ("open", "http://127.0.0.1:9999"),
    ]


def test_a_failed_verify_stops_the_backend_it_started(monkeypatch, calls):
    monkeypatch.setattr(health, "healthy", lambda url: False)
    start_fake(monkeypatch, calls, lambda: pytest.fail("waited"))

    def verify(url):
        raise SystemExit("wrong version")

    with pytest.raises(SystemExit, match="wrong version"):
        gateway.run_backend(1, verify)
    assert calls[-1] == ("stop", "dev-app: the backend")
    assert ("open", "http://127.0.0.1:9999") not in calls


def test_ctrl_c_stops_the_backend_and_returns_zero(monkeypatch, calls):
    monkeypatch.setattr(health, "healthy", lambda url: False)

    def interrupted():
        raise KeyboardInterrupt

    start_fake(monkeypatch, calls, interrupted)
    assert gateway.run_backend(1, open_browser=False) == 0
    assert calls[-1] == ("stop", "dev-app: the backend")


def test_the_backend_log_gets_a_header_and_the_output(monkeypatch, tmp_path, capfdbinary):
    monkeypatch.setattr(gateway, "ROOT", tmp_path)
    monkeypatch.setattr(
        gateway,
        "start_backend",
        lambda stack, stdout: subprocess.Popen(["echo", "hello"], stdout=stdout),
    )
    backend, output = gateway.start_logged_backend(1)
    backend.wait()
    output.join()
    log = (tmp_path / ".dev-vault" / "backend.log").read_text()
    assert "scripts/dev-app" in log
    assert log.endswith("hello\n")


def test_the_gateway_and_its_workers_write_no_bytecode_into_the_worktree():
    ## the variable must reach the workers through the gateway's environment
    words = shlex.split(gateway.BACKEND)
    assert "PYTHONDONTWRITEBYTECODE=1" in words[words.index("export") :]
    assert "PYTHONDONTWRITEBYTECODE" in PASSED_ON


def test_the_gateway_and_its_workers_import_the_copy_of_the_source():
    words = shlex.split(gateway.BACKEND)
    assert f"PYTHONPATH={gateway.SOURCE_COPY}" in words[words.index("export") :]
    assert "PYTHONPATH" in PASSED_ON
    assert gateway.BACKEND.startswith(f"{gateway.COPY_SOURCE} && ")


def modes(root: Path) -> dict[str, int]:
    return {
        str(path.relative_to(root)): stat.S_IMODE(path.stat().st_mode)
        for path in [root, *root.rglob("*")]
    }


@pytest.mark.parametrize("umask_mode", [0o700, 0o755], ids=["umask_077", "umask_022"])
def test_the_copy_of_a_worktree_is_readable_by_every_uid(tmp_path: Path, umask_mode: int):
    """A worker's uid can read the copy also of a worktree checked out with umask 077."""
    file_mode = umask_mode & 0o666
    worktree = tmp_path / "src"
    package = worktree / "backend/src/bwtidy"
    (package / "gateway").mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "gateway/app.py").write_text("")
    (worktree / "docs").mkdir()
    (worktree / "docs/restore.md").write_text("# Restore\n")
    (worktree / "docs/restore.py").write_text("print()\n")
    for path in worktree.rglob("*"):
        path.chmod(umask_mode if path.is_dir() else file_mode)
    worktree.chmod(umask_mode)
    app_docs = tmp_path / "app/docs"
    app_docs.mkdir(parents=True)
    copy = tmp_path / "copy"
    before = modes(worktree)
    script = (
        gateway.COPY_SOURCE.replace(gateway.SOURCE_COPY, str(copy))
        .replace("/src/backend/", f"{worktree}/backend/")
        .replace("/src/docs/", f"{worktree}/docs/")
        .replace("/app/docs/", f"{app_docs}/")
    )
    subprocess.run(["sh", "-c", script], check=True)
    subprocess.run(["sh", "-c", script], check=True)
    assert modes(copy) == {
        ".": 0o755,
        "bwtidy": 0o755,
        "bwtidy/__init__.py": 0o644,
        "bwtidy/gateway": 0o755,
        "bwtidy/gateway/app.py": 0o644,
    }
    assert stat.S_IMODE((app_docs / "restore.md").stat().st_mode) == 0o644
    assert (app_docs / "restore.md").read_text() == "# Restore\n"
    assert stat.S_IMODE((app_docs / "restore.py").stat().st_mode) == 0o644
    assert (app_docs / "restore.py").read_text() == "print()\n"
    assert modes(worktree) == before
