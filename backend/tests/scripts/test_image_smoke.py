import json
import subprocess

import pytest

from bwtidy.gateway.settings import DEFAULT_UID_BASE

REVISION = "c3894f34c1d2c1b1629cd6b99aa0b23bfadb119b"
CONFIG = {
    "Labels": {
        "org.opencontainers.image.version": "1.0.0-beta.5",
        "org.opencontainers.image.revision": REVISION,
    },
    "Env": ["PATH=/usr/bin", "BWTIDY_COMMIT=261204 c3894f3"],
}
EXPECTED = "1.0.0-beta.5 (261204 c3894f3)"


class FakeDocker:
    """Answers the docker commands of image-smoke like a docker with a working image."""

    def __init__(self):
        self.calls = []
        self.config = CONFIG
        self.health = [{"status": "ok", "version": EXPECTED}]
        self.running = True
        self.bw = subprocess.CompletedProcess([], 0, "2026.11.0\n", "")
        self.missing = False

    def __call__(self, command, **kwargs):
        if self.missing:
            raise FileNotFoundError(command[0])
        assert command[0] == "docker"
        assert kwargs["timeout"] > 0
        args = command[1:]
        self.calls.append(args)
        if args[:2] == ["image", "inspect"] and self.config is None:
            return self.answer(1, "", "No such image")
        if args[:2] == ["image", "inspect"]:
            return self.answer(0, json.dumps(self.config))
        if args[:2] == ["container", "inspect"]:
            return self.answer(0, "true\n" if self.running else "false\n")
        if args[0] == "exec":
            answer = self.health.pop(0) if len(self.health) > 1 else self.health[0]
            if answer is None:
                return self.answer(1, "", "Connection refused")
            return self.answer(0, json.dumps(answer) + "\n")
        if args[0] == "run" and "--detach" in args:
            return self.answer(0, "f00d\n")
        if args[0] == "run":
            return self.bw
        if args[0] in ("rm", "logs"):
            return self.answer(0, "the gateway's log\n")
        raise AssertionError(f"unexpected docker {args}")

    @staticmethod
    def answer(code, out, err=""):
        return subprocess.CompletedProcess([], code, out, err)

    def started(self):
        return [args[args.index("--name") + 1] for args in self.calls if args[0] == "run"]

    def removed(self):
        return [args[-1] for args in self.calls if args[0] == "rm"]


@pytest.fixture
def smoke(load_script, monkeypatch):
    module = load_script("image-smoke")
    fake = FakeDocker()
    monkeypatch.setattr(module.subprocess, "run", fake)
    clock = iter(range(0, 10_000, 5))
    monkeypatch.setattr(module.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    module.fake = fake
    return module


def test_the_uid_is_the_gateways_default_base(smoke):
    assert smoke.UID_BASE == DEFAULT_UID_BASE


def test_help_and_wrong_arguments_start_nothing(smoke, capsys):
    assert smoke.main(["--help"]) == 0
    assert "scripts/image-smoke IMAGE" in capsys.readouterr().out
    assert smoke.main([]) == 2
    assert smoke.main(["a", "b"]) == 2
    assert smoke.main(["--keep"]) == 2
    assert "scripts/image-smoke IMAGE" in capsys.readouterr().err
    assert smoke.fake.calls == []


def test_a_working_image_passes_and_leaves_nothing_behind(smoke, capsys):
    smoke.fake.health = [None, None, {"status": "ok", "version": EXPECTED}]
    assert smoke.main(["bwtidy:smoke"]) == 0
    out = capsys.readouterr().out
    assert f"version {EXPECTED}" in out
    assert f"bw 2026.11.0 runs as uid {DEFAULT_UID_BASE}" in out
    assert out.endswith("bwtidy:smoke passes\n")
    gateway, bw = smoke.fake.started()
    assert sorted(smoke.fake.removed()) == sorted([gateway, bw])
    runs = [args for args in smoke.fake.calls if args[0] == "run"]
    for args in runs:
        assert args[args.index("--network") + 1] == "none"
        assert "--publish" not in args and "-p" not in args
    assert "/data/accounts" in runs[0]
    assert runs[0][-1] == "bwtidy:smoke"
    assert runs[1][runs[1].index("--user") + 1] == f"{DEFAULT_UID_BASE}:{DEFAULT_UID_BASE}"
    assert f"HOME={smoke.BW_HOME}" in runs[1]
    assert f"{smoke.BW_HOME}:mode=1777" in runs[1]
    assert runs[1][-3:] == ["bw", "bwtidy:smoke", "--version"]


def fails(smoke, capsys, why):
    """Runs the script, which must fail saying why and remove every container it started."""
    assert smoke.main(["bwtidy:smoke"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("image-smoke: bwtidy:smoke fails: ")
    assert why in err
    assert set(smoke.fake.started()) <= set(smoke.fake.removed())
    return err


def test_bw_failing_as_the_account_uid_fails(smoke, capsys):
    error = "Error: Cannot find module '/usr/local/lib/bwtidy/unref-share-timers.js'"
    smoke.fake.bw = subprocess.CompletedProcess([], 1, "", error)
    err = fails(smoke, capsys, f"bw --version as uid {DEFAULT_UID_BASE} exits 1")
    assert "Cannot find module" in err


def test_bw_printing_no_version_fails(smoke, capsys):
    smoke.fake.bw = subprocess.CompletedProcess([], 0, "\n", "")
    fails(smoke, capsys, "bw --version as uid")


def test_a_health_of_another_version_fails(smoke, capsys):
    smoke.fake.health = [{"status": "ok", "version": "1.0.0-beta.5"}]
    fails(smoke, capsys, f"not status ok and version '{EXPECTED}'")
    assert len(smoke.fake.started()) == 1


def test_a_health_that_never_answers_fails_with_the_log(smoke, capsys):
    smoke.fake.health = [None]
    err = fails(smoke, capsys, f"did not answer within {smoke.START_TIMEOUT:g} s")
    assert "the gateway's log" in err


def test_a_gateway_that_stops_fails_at_once(smoke, capsys):
    smoke.fake.health = [None]
    smoke.fake.running = False
    fails(smoke, capsys, "the container stopped before /api/health answered")
    assert len([args for args in smoke.fake.calls if args[0] == "exec"]) == 1


@pytest.mark.parametrize(
    ("config", "why"),
    [
        ({**CONFIG, "Labels": {}}, "lacks the label"),
        ({**CONFIG, "Env": ["BWTIDY_COMMIT="]}, "BWTIDY_COMMIT is ''"),
        ({**CONFIG, "Env": ["BWTIDY_COMMIT=261204 abcdef0"]}, "not the commit of the label"),
    ],
)
def test_an_image_without_its_labels_or_commit_fails_before_starting(smoke, capsys, config, why):
    smoke.fake.config = config
    fails(smoke, capsys, why)
    assert smoke.fake.started() == []


def test_a_missing_image_fails(smoke, capsys):
    smoke.fake.config = None
    fails(smoke, capsys, "no image bwtidy:smoke in the local docker: No such image")
    assert smoke.fake.started() == []


def test_a_missing_docker_fails(smoke, capsys):
    smoke.fake.missing = True
    fails(smoke, capsys, "docker is not installed")
