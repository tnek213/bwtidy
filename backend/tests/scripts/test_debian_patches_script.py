import subprocess

import pytest
from devlib.patches import DebianPatch

PATCH = DebianPatch("Dockerfile", "passwd", "python:3@sha256:abc")


@pytest.fixture
def script(load_script):
    return load_script("debian-patches")


def docker(script, monkeypatch, returncode: int, stdout: str) -> list[list[str]]:
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, returncode, stdout, "the error")

    monkeypatch.setattr(script.subprocess, "run", run)
    return calls


def test_a_base_image_without_the_fix_keeps_the_upgrade(script, monkeypatch, capsys):
    calls = docker(script, monkeypatch, 0, "1:4.17.4-2\n")
    assert script.problem(PATCH, "1:4.17.5") is None
    assert "passwd: still needed" in capsys.readouterr().out
    [argv] = calls
    assert argv[:2] == ["docker", "run"]
    assert PATCH.image in argv
    assert argv[-2:] == ["passwd", "1:4.17.5"]


def test_a_base_image_with_the_fix_says_what_to_remove(script, monkeypatch):
    docker(script, monkeypatch, 0, "1:4.17.5\nfixed\n")
    problem = script.problem(PATCH, "1:4.17.5")
    assert problem.startswith("Dockerfile need not upgrade passwd any more")
    assert "dev/patches.md" in problem


def test_a_package_the_base_image_lacks_is_named(script, monkeypatch):
    docker(script, monkeypatch, 3, "")
    assert "which the base image python:3@sha256:abc lacks" in script.problem(PATCH, "1")


def test_a_failed_docker_run_is_an_error_and_no_verdict(script, monkeypatch):
    docker(script, monkeypatch, 125, "")
    with pytest.raises(SystemExit, match="the error"):
        script.problem(PATCH, "1")
