import json
from pathlib import Path

import pytest


@pytest.fixture
def coverage(load_script, monkeypatch):
    monkeypatch.setenv("BWTIDY_TEST_HISTORY", "0")
    module = load_script("coverage")
    monkeypatch.setattr(module.ci, "ensure_deps", lambda checks: None)
    return module


def vitest_output(statements: float, branches: float) -> str:
    return (
        "=============================== Coverage summary ===============================\n"
        f"Statements   : {statements}% ( 900/1000 )\n"
        f"Branches     : {branches}% ( 440/500 )\n"
        "Functions    : 91.2% ( 300/329 )\n"
        "Lines        : 95.1% ( 880/925 )\n"
    )


def stub_commands(coverage, monkeypatch, statements: dict[str, float], failing=()) -> list:
    """Every part's command writes the report it would, with the statements of its part."""
    calls = []

    def run_command(argv, cwd, env):
        calls.append((argv, cwd, env))
        name = next(name for name, part in coverage.PARTS.items() if part.cwd == cwd)
        code = 1 if name in failing else 0
        if name == "frontend":
            return code, vitest_output(statements[name], 85.0)
        [report] = [arg.split(":", 1)[1] for arg in argv if arg.startswith("--cov-report=json:")]
        covered = round(statements[name] * 10)
        totals = {
            "covered_lines": covered,
            "num_statements": 1000,
            "covered_branches": 80,
            "num_branches": 100,
        }
        Path(report).write_text(json.dumps({"totals": totals}))
        return code, "pytest output\n"

    monkeypatch.setattr(coverage, "run_command", run_command)
    return calls


def test_it_passes_when_every_part_covers_90_percent_of_its_statements(
    coverage, monkeypatch, capsys
):
    stub_commands(coverage, monkeypatch, {"backend": 90.0, "demo": 96.0, "frontend": 90.0})
    assert coverage.main([]) == 0
    out = capsys.readouterr().out
    assert "coverage: backend: 90.0% of statements, 80.0% of branches" in out
    assert "coverage: demo: 96.0% of statements, 80.0% of branches" in out
    assert "coverage: frontend: 90.0% of statements, 85.0% of branches" in out


@pytest.mark.parametrize("below", ["backend", "demo", "frontend"])
def test_a_part_below_90_percent_of_its_statements_fails(coverage, monkeypatch, capsys, below):
    statements = {"backend": 95.0, "demo": 95.0, "frontend": 95.0, below: 89.9}
    stub_commands(coverage, monkeypatch, statements)
    assert coverage.main([]) == 1
    assert f"{below} covers less than 90% of its statements" in capsys.readouterr().err


def test_a_failed_test_run_fails_even_above_the_floor(coverage, monkeypatch, capsys):
    stub_commands(
        coverage, monkeypatch, {"backend": 95.0, "demo": 95.0, "frontend": 95.0}, ["demo"]
    )
    assert coverage.main([]) == 1
    assert "demo: its run failed with exit code 1" in capsys.readouterr().err


def test_a_part_without_a_report_fails(coverage, monkeypatch, capsys):
    monkeypatch.setattr(coverage, "run_command", lambda argv, cwd, env: (0, "no summary\n"))
    assert coverage.main(["frontend"]) == 1
    assert "frontend: no coverage report" in capsys.readouterr().err


def test_named_parts_run_alone_and_an_unknown_part_is_refused(coverage, monkeypatch, capsys):
    calls = stub_commands(coverage, monkeypatch, {"demo": 95.0})
    assert coverage.main(["demo"]) == 0
    assert [cwd for _, cwd, _ in calls] == [coverage.ci.DEMO]
    assert coverage.main(["docs"]) == 2
    assert "usage: coverage" in capsys.readouterr().err


def test_the_backend_runs_the_ci_test_paths_without_timing_tests_and_testmon(
    coverage, monkeypatch, tmp_path
):
    monkeypatch.delenv("PYTEST_WORKERS", raising=False)
    monkeypatch.setattr(coverage.ci, "machine_workers", lambda groups: coverage.ci.Workers(3, 2))
    part = coverage.PARTS["backend"]
    argv = part.argv(tmp_path)
    assert argv[argv.index("pytest") + 1 : argv.index("pytest") + 4] == list(coverage.ci.TEST_PATHS)
    assert argv[argv.index("-m") : argv.index("-m") + 2] == ["-m", "not timing"]
    assert argv[argv.index("-p") : argv.index("-p") + 2] == ["-p", "no:testmon"]
    assert "--cov=bwtidy" in argv
    assert "--cov-branch" in argv
    env = part.env(tmp_path)
    assert env["PYTEST_XDIST_AUTO_NUM_WORKERS"] == "3"
    ## the data file goes to the scratch directory, never into the repo
    assert Path(env["COVERAGE_FILE"]).parent == tmp_path


def test_the_frontend_turns_coverage_on_with_its_reports_in_the_scratch_directory(
    coverage, tmp_path
):
    argv = coverage.PARTS["frontend"].argv(tmp_path)
    assert argv[:3] == ["npx", "vitest", "run"]
    assert "--coverage.enabled" in argv
    assert f"--coverage.reportsDirectory={tmp_path / 'frontend'}" in argv


def test_the_vitest_summary_gives_statements_and_branches(coverage):
    assert coverage.read_vitest_summary(vitest_output(95.62, 88.04)) == (95.62, 88.04)
