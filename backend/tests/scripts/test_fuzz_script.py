import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture(scope="module")
def fuzz(load_script):
    return load_script("fuzz")


def test_no_arguments_fuzz_for_the_default_budget(fuzz):
    options = fuzz.parse([])
    assert options.seconds == fuzz.DEFAULT_SECONDS
    assert options.findings is None


def test_seconds_and_findings_are_read(fuzz):
    options = fuzz.parse(["900", "--findings", "out"])
    assert options.seconds == 900
    assert options.findings == Path("out")
    assert fuzz.parse(["--findings", "out", "60"]).seconds == 60


@pytest.mark.parametrize("args", [["0"], ["-5"], ["ten"], ["1", "2"], ["--findings"]])
def test_anything_else_is_refused(fuzz, args):
    with pytest.raises(SystemExit):
        fuzz.parse(args)


def test_the_command_runs_one_process_of_the_fuzz_group(fuzz, tmp_path):
    argv = fuzz.command(600, tmp_path / "corpus", tmp_path / "findings")
    assert argv[:5] == ["uv", "run", "--locked", "--group", "fuzz"]
    assert "-max_total_time=600" in argv
    assert f"-artifact_prefix={tmp_path / 'findings'}/" in argv
    assert argv[-1] == str(tmp_path / "corpus")
    assert not [arg for arg in argv if arg.startswith(("-jobs", "-workers", "-fork"))]


def run_main(fuzz, monkeypatch, tmp_path, returncode, write=None):
    seen = {}

    def fake_run(argv, cwd, check):
        corpus = Path(argv[-1])
        seen["corpus"] = corpus
        seen["seeds"] = sorted(path.name for path in corpus.iterdir())
        seen["cwd"] = cwd
        if write:
            (tmp_path / "findings" / write).write_bytes(b"x")
        return SimpleNamespace(returncode=returncode)

    monkeypatch.setattr(subprocess, "run", fake_run)
    status = fuzz.main(["5", "--findings", str(tmp_path / "findings")])
    return status, seen


def test_it_fuzzes_a_copy_of_the_corpus(fuzz, monkeypatch, tmp_path, capsys):
    status, seen = run_main(fuzz, monkeypatch, tmp_path, 0)
    assert status == 0
    assert seen["cwd"] == fuzz.BACKEND
    assert seen["corpus"] != fuzz.CORPUS
    assert seen["seeds"] == sorted(path.name for path in fuzz.CORPUS.iterdir())
    assert not seen["corpus"].exists()
    assert str(tmp_path / "findings") in capsys.readouterr().out


def test_a_finding_fails_and_names_its_file(fuzz, monkeypatch, tmp_path, capsys):
    status, _ = run_main(fuzz, monkeypatch, tmp_path, 1, write="crash-abc")
    assert status == 1
    assert "crash-abc" in capsys.readouterr().out
