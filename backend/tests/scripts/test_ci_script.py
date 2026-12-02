import json
import os
import subprocess
import sys
import time

import pytest
import yaml

from tests.support.git_repo import cloned, commit, git


@pytest.fixture
def ci(load_script):
    return load_script("ci")


@pytest.fixture
def inline(ci, monkeypatch):
    """Run groups in this process so a test's stand-in checks change its own state."""
    monkeypatch.setattr(ci, "ensure_deps", lambda checks: None)

    def run(groups, fix):
        return all(ci.run_checks(checks, fix) for _, checks in groups)

    monkeypatch.setattr(ci, "run_groups", run)


def labels(checks):
    return {check.label for check in checks}


def test_the_normal_groups_contain_every_check_exactly_once(ci):
    grouped = [check for _, checks in ci.nonempty_groups(ci.CHECKS) for check in checks]
    assert grouped == ci.CHECKS
    assert [name for name, _ in ci.nonempty_groups(ci.CHECKS)] == list(ci.GROUP_NAMES)


def test_a_frontend_only_change_selects_only_the_frontend_group(ci):
    checks = ci.scoped_checks(["frontend/src/App.tsx"])
    assert {check.group for check in checks} == {"frontend"}
    assert labels(checks) == {
        "npm lint",
        "npm lint:deps",
        "npm lint:exports",
        "npm build",
        "npm test",
    }


def test_an_mcp_change_selects_backend_its_mirror_tests_and_the_reference(ci):
    checks = ci.scoped_checks(["backend/src/bwtidy/mcp/tools.py"])
    assert labels(checks) == {
        "ruff check",
        "ruff format",
        "ty check",
        "lint-imports",
        "pytest",
        "mcp-reference",
    }
    [pytest_check] = [check for check in checks if check.label == "pytest"]
    assert "tests/unit/mcp" in pytest_check.argv
    assert "tests/scripts" not in pytest_check.argv
    assert "tests/repo" not in pytest_check.argv


def test_a_backend_module_selects_its_mirrored_package_tests(ci):
    checks = ci.scoped_checks(["backend/src/bwtidy/writes/path.py"])
    [pytest_check] = [check for check in checks if check.label == "pytest"]
    assert "tests/unit/writes" in pytest_check.argv
    assert "tests/unit" not in pytest_check.argv


def test_a_change_to_ci_itself_selects_everything(ci):
    assert ci.scoped_checks(["scripts/ci"]) == ci.CHECKS


def test_an_unknown_or_shared_change_selects_everything(ci):
    assert ci.scoped_checks(["scripts/devlib/prepush.py"]) == ci.CHECKS
    assert ci.scoped_checks(["what/is/this.txt"]) == ci.CHECKS
    assert ci.scoped_checks(["pyproject.toml"]) == ci.CHECKS


def test_docs_and_lock_changes_select_their_checks(ci):
    docs = ci.scoped_checks(["docs/index.md"])
    assert labels(docs) == {"markdownlint", "docs-lint", "docs-site"}
    lock = ci.scoped_checks(["backend/uv.lock"])
    assert {"versions", "lock files", "third-party"} <= labels(lock)


def test_changes_include_both_sides_of_a_rename_and_untracked_paths(ci, monkeypatch, tmp_path):
    clone = cloned(tmp_path)
    filename = "frontend/with a space.ts"
    commit(clone, filename, "const value = 1")
    git(clone, "push", "--quiet", "origin", "main")
    git(clone, "switch", "-c", "feature")
    commit(clone, "frontend/committed.ts", "const value = 2")
    (clone / "docs").mkdir()
    git(clone, "mv", filename, "docs/moved.ts")
    (clone / "frontend/committed.ts").write_text("const value = 3")
    untracked = "frontend/untracked\nfile.ts"
    (clone / untracked).touch()
    monkeypatch.setattr(ci, "ROOT", clone)
    assert ci.changed_files() == sorted(
        [filename, "docs/moved.ts", "frontend/committed.ts", untracked]
    )


def test_a_removed_unit_test_falls_back_to_an_existing_path(ci, monkeypatch, tmp_path):
    (tmp_path / "tests/unit").mkdir(parents=True)
    monkeypatch.setattr(ci, "BACKEND", tmp_path)
    assert ci.backend_test_paths("backend/tests/unit/test_removed.py") == {"tests/unit"}
    assert ci.backend_test_paths("backend/tests/unit/removed/test_module.py") == {"tests/unit"}


def test_an_empty_quick_diff_runs_nothing_and_says_so(ci, inline, monkeypatch, capsys):
    monkeypatch.setattr(ci, "changed_files", lambda ref: [])
    monkeypatch.setattr(ci, "ensure_deps", lambda checks: pytest.fail("dependencies installed"))
    assert ci.main(["--tier", "quick"]) == 0
    assert "nothing to run" in capsys.readouterr().out


def test_changed_groups_lists_only_the_touched_groups(ci, monkeypatch, capsys):
    monkeypatch.setattr(ci, "changed_files", lambda ref: ["frontend/src/App.tsx"])
    assert ci.main(["--changed-groups"]) == 0
    assert capsys.readouterr().out.splitlines() == ["frontend"]


def test_changed_groups_accepts_the_pull_requests_base(ci, monkeypatch, capsys):
    def changed_files(ref):
        assert ref == "feature-base"
        return ["demo/README"]

    monkeypatch.setattr(ci, "changed_files", changed_files)
    assert ci.main(["--changed-groups", "feature-base"]) == 0
    assert capsys.readouterr().out.splitlines() == ["demo"]


def test_a_missing_merge_base_selects_every_group(ci, monkeypatch, capsys):
    monkeypatch.setattr(ci, "changed_files", lambda ref: None)
    assert ci.main(["--changed-groups"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[-len(ci.GROUP_NAMES) :] == list(ci.GROUP_NAMES)


@pytest.mark.parametrize(
    "args",
    [
        ["--bad"],
        ["--quick"],
        ["--tier"],
        ["--tier", "quick", "--tier", "normal"],
        ["--fix", "x"],
        ["--group", "bad"],
        ["--changed-groups", "--fix"],
        ["--tier", "deep", "--group", "repo"],
    ],
)
def test_a_bad_argument_prints_the_usage_and_returns_2(ci, capsys, args):
    assert ci.main(args) == 2
    assert "usage: ci [--fix] [--tier quick|normal|deep]" in capsys.readouterr().err


def test_fix_runs_markdownlint_fix_before_the_first_check(ci, inline, monkeypatch):
    order = []
    fix = ci.Check("markdownlint --fix", ci.ROOT, lambda: order.append("fix"))
    first = ci.Check("markdownlint", ci.ROOT, lambda: order.append("check"))
    monkeypatch.setattr(ci, "MARKDOWN_FIX", fix)
    monkeypatch.setattr(ci, "CHECKS", [first])
    assert ci.main(["--fix"]) == 0
    assert order == ["fix", "check"]


def test_without_fix_markdownlint_fixes_nothing(ci, inline, monkeypatch):
    order = []
    fix = ci.Check("markdownlint --fix", ci.ROOT, lambda: order.append("fix"))
    first = ci.Check("markdownlint", ci.ROOT, lambda: order.append("check"))
    monkeypatch.setattr(ci, "MARKDOWN_FIX", fix)
    monkeypatch.setattr(ci, "CHECKS", [first])
    assert ci.main([]) == 0
    assert order == ["check"]


def test_a_markdownlint_finding_fails_ci_with_its_file_line_and_rule(
    ci, inline, monkeypatch, capsys
):
    findings = "docs/bad.md:5:1 error MD004/ul-style Unordered list style"
    check = ci.Check("markdownlint", ci.ROOT, lambda: findings)
    monkeypatch.setattr(ci, "CHECKS", [check])
    assert ci.main([]) == 1
    assert f"FAILED: markdownlint: {findings}" in capsys.readouterr().err


def test_the_deep_tier_runs_the_stack_suites_after_the_normal_groups(ci, monkeypatch):
    calls = []
    monkeypatch.setattr(ci, "ensure_deps", lambda checks: None)
    monkeypatch.setattr(
        ci,
        "run_groups",
        lambda groups, fix: calls.append([name for name, _ in groups]) or True,
    )
    assert ci.main(["--tier", "deep"]) == 0
    assert calls == [list(ci.GROUP_NAMES), ["integration"], ["e2e"], ["docs-shots"]]


def test_pytest_and_vitest_split_the_cores_unless_the_caller_chooses(ci, monkeypatch):
    monkeypatch.setattr(ci.os, "cpu_count", lambda: 12)
    monkeypatch.delenv("PYTEST_WORKERS", raising=False)
    monkeypatch.delenv("VITEST_MAX_WORKERS", raising=False)
    assert ci.pytest_env(True)["PYTEST_XDIST_AUTO_NUM_WORKERS"] == "6"
    assert ci.pytest_env(False)["PYTEST_XDIST_AUTO_NUM_WORKERS"] == "12"
    assert ci.vitest_env(True)["VITEST_MAX_WORKERS"] == "6"
    assert "VITEST_MAX_WORKERS" not in ci.vitest_env(False)
    monkeypatch.setenv("PYTEST_WORKERS", "3")
    monkeypatch.setenv("VITEST_MAX_WORKERS", "4")
    argv = ci.pytest_check().argv
    assert argv[argv.index("-n") + 1] == "3"
    assert ci.vitest_env(True)["VITEST_MAX_WORKERS"] == "4"


def test_each_groups_output_is_buffered_and_printed_together(ci, capfd):
    groups = [
        (
            "repo",
            [ci.Check("one", ci.ROOT, [sys.executable, "-c", "print('one output')"])],
        ),
        (
            "backend",
            [ci.Check("two", ci.ROOT, [sys.executable, "-c", "print('two output')"])],
        ),
    ]
    assert ci.run_groups(groups, False)
    out = capfd.readouterr().out
    assert "ci: repo group\n--> one\none output\n" in out
    assert "ci: backend group\n--> two\ntwo output\n" in out


def test_a_failed_group_stops_the_other_groups(ci, capfd):
    groups = [
        ("repo", [ci.Check("failure", ci.ROOT, [sys.executable, "-c", "raise SystemExit(1)"])]),
        (
            "backend",
            [
                ci.Check(
                    "waiting",
                    ci.ROOT,
                    [sys.executable, "-c", "import time\ntime.sleep(30)"],
                )
            ],
        ),
    ]
    started = time.monotonic()
    assert not ci.run_groups(groups, False)
    assert time.monotonic() - started < 15
    assert "stopped after another group failed" in capfd.readouterr().out


def test_a_check_that_cannot_start_prints_the_error_in_its_group(ci, capfd, tmp_path):
    missing = tmp_path / "missing-check"
    groups = [("repo", [ci.Check("missing", ci.ROOT, [str(missing)])])]
    assert not ci.run_groups(groups, False)
    out = capfd.readouterr().out
    assert "ci: repo group\n--> missing\n" in out
    assert "FileNotFoundError" in out
    assert str(missing) in out


@pytest.fixture
def workflow_jobs(ci):
    workflow = ci.ROOT / ".github/workflows/ci.yml"
    return yaml.safe_load(workflow.read_text())["jobs"]


@pytest.mark.parametrize(
    "base, selector_exit, expected",
    [
        ("", 1, "changed=true"),
        ("base", 0, "changed=false"),
        ("base", 1, ""),
    ],
)
def test_github_runs_main_in_full_and_treats_a_selector_failure_as_failed(
    workflow_jobs, tmp_path, base, selector_exit, expected
):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    selector = scripts / "ci"
    selector.write_text(f"#!/bin/sh\nprintf 'backend\\n'\nexit {selector_exit}\n")
    selector.chmod(0o755)
    output = tmp_path / "output"
    step = workflow_jobs["frontend"]["steps"][1]
    result = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=tmp_path,
        env={**os.environ, "BASE": base, "GITHUB_OUTPUT": str(output)},
    )
    if expected:
        assert result.returncode == 0
        assert output.read_text().strip() == expected
    else:
        assert result.returncode != 0
        assert not output.exists()


@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped"])
def test_github_ci_fails_if_any_required_group_did_not_pass(workflow_jobs, result):
    aggregate = workflow_jobs["ci"]
    assert set(aggregate["needs"]) == (workflow_jobs.keys() - {"ci"})
    results = {name: {"result": "success"} for name in aggregate["needs"]}
    results["pytest"] = {"result": result}
    check = subprocess.run(
        ["bash", "-e", "-c", aggregate["steps"][0]["run"]],
        env={**os.environ, "RESULTS": json.dumps(results)},
        capture_output=True,
        text=True,
    )
    assert (check.returncode == 0) == (result == "success")
    if result != "success":
        assert f"pytest: {result}" in check.stdout
