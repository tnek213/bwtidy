import json
import os
import subprocess
import sys
import time

import pytest
import yaml
from devlib import suite_scope

from tests.support.git_repo import cloned, commit, git


@pytest.fixture
def ci(load_script, monkeypatch):
    monkeypatch.setenv("BWTIDY_TEST_HISTORY", "0")
    return load_script("ci")


@pytest.fixture
def inline(ci, monkeypatch):
    """Run groups in this process so a test's stand-in checks change its own state."""
    monkeypatch.setattr(ci, "ensure_deps", lambda checks: None)
    monkeypatch.setattr(ci, "changed_files", lambda: [])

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


def test_the_restore_script_selects_backend_lint_and_its_tests(ci):
    checks = ci.scoped_checks(["docs/restore.py"])
    assert {"docs-lint", "docs-site", "ruff check", "ruff format", "ty check"} <= labels(checks)
    [pytest] = [check for check in checks if check.label == "pytest"]
    assert "tests/repo/test_restore_doc.py" in pytest.argv
    assert "tests/unit/backups/test_collect.py" in pytest.argv


@pytest.mark.parametrize("path", ["docs/restore.md", "docs/restore.py"])
def test_the_restore_files_select_the_backup_import(path):
    selected = suite_scope.select([path])
    assert selected.integration == {"tests/integration/test_backup_import.py"}
    assert not selected.full_integration


def test_docs_and_lock_changes_select_their_checks(ci):
    docs = ci.scoped_checks(["docs/index.md"])
    assert labels(docs) == {"markdownlint", "docs-lint", "docs-site"}
    lock = ci.scoped_checks(["backend/uv.lock"])
    assert {"versions", "lock files", "third-party"} <= labels(lock)


def test_the_demo_group_installs_the_chromium_of_the_demo(ci, monkeypatch):
    runs = []
    monkeypatch.setattr(ci.subprocess, "run", lambda args, cwd, check: runs.append((args, cwd)))
    ci.ensure_deps([check for check in ci.CHECKS if check.group == "demo"])
    assert runs == [
        (["uv", "sync", "--locked", "--quiet"], ci.DEMO),
        (["uv", "run", "--locked", "--quiet", "playwright", "install", "chromium"], ci.DEMO),
    ]
    runs.clear()
    ci.ensure_deps([check for check in ci.CHECKS if check.group == "backend"])
    assert all("playwright" not in args for args, _ in runs)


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


def test_normal_runs_the_files_that_cover_a_changed_api(ci, monkeypatch):
    calls = []
    monkeypatch.setattr(ci, "ensure_deps", lambda checks: None)
    monkeypatch.setattr(ci.stacks, "default_stacks", lambda: 3)
    monkeypatch.setattr(ci, "changed_files", lambda: ["backend/src/bwtidy/api/generator.py"])
    monkeypatch.setattr(ci, "run_groups", lambda groups, fix: calls.append(dict(groups)) or True)

    assert ci.main(["--tier", "normal"]) == 0

    assert list(calls[0]) == list(ci.GROUP_NAMES)
    assert list(calls[1]) == ["prepare dev stacks"]
    assert list(calls[2]) == ["integration", "e2e"]
    [integration] = calls[2]["integration"]
    [e2e] = calls[2]["e2e"]
    assert integration.argv[3:] == ["tests/integration/test_generator.py"]
    assert e2e.argv[4:] == [
        "tests/e2e/docs/test_reference.py",
        "tests/e2e/test_accessibility.py",
        "tests/e2e/test_create_item.py",
        "tests/e2e/test_generator.py",
    ]
    assert integration.env(False)["BWTIDY_STACK"] == "3"
    assert e2e.env(False)["BWTIDY_STACK"] == "1"


@pytest.mark.parametrize(
    "path",
    [
        "scripts/dev-vault",
        "scripts/devlib/stacks.py",
        "compose.dev.yaml",
        "backend/src/bwtidy/gateway/app.py",
        "backend/tests/support/docs_shots.py",
        "backend/tests/conftest.py",
    ],
)
def test_a_shared_change_selects_both_full_suites(path):
    selected = suite_scope.select([path])
    assert selected.full_integration
    assert selected.full_e2e


def test_a_docs_change_selects_both_browser_checks():
    selected = suite_scope.select(["overrides/main.html"])
    assert selected.e2e == {"tests/e2e/test_docs_site.py", "tests/e2e/test_docs_accessibility.py"}


def test_a_changed_browser_file_is_selected_on_its_own():
    path = "tests/e2e/test_grid.py"
    assert suite_scope.select([f"backend/{path}"]) == suite_scope.Selection(e2e={path})


@pytest.mark.parametrize(
    "path", ["compose.yaml", "compose.vault-only.yaml", "vault-only/Corefile", "example.env"]
)
def test_a_compose_change_selects_the_vault_only_stack_test(path):
    expected = {"tests/e2e/test_vault_only_compose.py"} if path != "example.env" else set()
    assert suite_scope.select([path]) == suite_scope.Selection(e2e=expected)


def test_a_removed_browser_file_selects_the_whole_suite():
    selected = suite_scope.select(["backend/tests/e2e/test_removed.py"])
    assert selected.full_e2e
    assert not selected.full_integration


def test_only_the_needed_stack_is_prepared_for_one_browser_file(ci, monkeypatch):
    stacks = []
    monkeypatch.setattr(ci.stacks, "run_stacks", lambda commands, numbers: stacks.extend(numbers))
    selection = suite_scope.Selection(e2e={"tests/e2e/test_grid.py"})
    prepare, run = ci.dev_phases(selection, False, 3)
    [reset] = dict(prepare)["prepare dev stacks"]
    reset.argv()
    assert stacks == [1]
    [e2e] = dict(run)["e2e"]
    assert e2e.argv[1:] == ["--prepared", "--stacks", "1", "tests/e2e/test_grid.py"]


@pytest.mark.parametrize("count", [1, 3])
def test_the_deep_tier_measures_coverage_and_runs_all_four_suites_on_one_pool(
    ci, monkeypatch, count
):
    calls = []
    resets = []
    monkeypatch.setattr(ci, "ensure_deps", lambda checks: None)
    monkeypatch.setattr(ci.stacks, "default_stacks", lambda: count)
    monkeypatch.setattr(ci.stacks, "run_stacks", lambda commands, numbers: resets.append(numbers))
    monkeypatch.setattr(ci, "run_groups", lambda groups, fix: calls.append(dict(groups)) or True)
    monkeypatch.setattr(ci, "changed_files", lambda: pytest.fail("deep used changed paths"))

    assert ci.main(["--tier", "deep"]) == 0

    assert list(calls[0]) == list(ci.GROUP_NAMES)
    [coverage] = calls[1]["coverage"]
    assert coverage.argv == [str(ci.SCRIPTS / "coverage")]
    [prepare] = calls[2]["prepare dev stacks"]
    prepare.argv()
    assert resets == [list(range(1, count + 1))]
    groups = calls[3]
    if count == 1:
        [shots, reset, integration, reset_again, e2e] = groups["dev stacks"]
        reset_again.argv()
    else:
        [shots, reset, integration] = groups["docs and integration"]
        [e2e] = groups["e2e"]
    reset.argv()
    assert resets[-1] == [count]
    assert shots.argv[1:] == ["--prepared"]
    assert integration.argv[1:] == ["--stacks", "1"]
    assert shots.env(False)["BWTIDY_STACK"] == integration.env(False)["BWTIDY_STACK"] == str(count)
    assert e2e.argv[1:] == ["--prepared", "--stacks", str(max(1, count - 1))]
    [demo] = calls[4]["demo-stack"]
    assert demo.argv[1:] == ["test"]


BOTH = {"pytest", "frontend"}


@pytest.mark.parametrize(
    ("groups", "busy", "memory", "expected"),
    [
        (BOTH, 0, None, (6, 6)),
        (BOTH, 0, 64_000, (6, 6)),
        ## another suite keeps half the cores busy
        (BOTH, 6, None, (3, 3)),
        ## a full machine still leaves a quarter of the cores to the tests
        (BOTH, 12, None, (1, 1)),
        ## half the memory that six workers of each need beside the reserve
        (BOTH, 0, 1536 + 2304, (3, 3)),
        (BOTH, 0, 1000, (1, 1)),
        ({"pytest"}, 0, None, (12, 12)),
        ({"pytest"}, 0, 1536 + 1024, (4, 12)),
        ({"pytest"}, 10, None, (3, 3)),
        ({"frontend"}, 0, None, (12, 12)),
        ({"frontend"}, 0, 1536 + 1024, (12, 2)),
        ({"frontend", "repo", "demo"}, 4, 1536 + 2048, (8, 4)),
    ],
)
def test_the_test_groups_fit_the_free_cores_and_memory(ci, groups, busy, memory, expected):
    assert ci.worker_counts(groups, 12, busy, memory) == ci.Workers(*expected)


def test_the_machine_is_read_from_proc(ci, monkeypatch, tmp_path):
    stat = tmp_path / "stat"
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:       16000000 kB\nMemAvailable:    3932160 kB\n")
    samples = iter(["cpu  100 0 100 700 100 0 0 0 0 0\n", "cpu  400 0 200 1000 200 0 0 0 0 0\n"])
    monkeypatch.setattr(ci, "PROC_STAT", stat)
    monkeypatch.setattr(ci, "PROC_MEMINFO", meminfo)
    monkeypatch.setattr(ci, "CPU_SAMPLE_SECONDS", 0)
    monkeypatch.setattr(ci.time, "sleep", lambda seconds: stat.write_text(next(samples)))
    stat.write_text(next(samples))
    monkeypatch.setattr(ci.os, "cpu_count", lambda: 12)
    ## 400 of 800 ticks were busy, so six of twelve cores
    assert ci.busy_cores(12) == 6
    assert ci.available_mb() == 3840
    samples = iter(["cpu  100 0 100 700 100 0 0 0 0 0\n", "cpu  100 0 100 700 100 0 0 0 0 0\n"])
    stat.write_text(next(samples))
    assert ci.machine_workers(BOTH) == ci.Workers(3, 3)


def test_a_system_without_proc_sizes_for_the_cores_alone(ci, monkeypatch, tmp_path):
    monkeypatch.setattr(ci, "PROC_STAT", tmp_path / "missing")
    monkeypatch.setattr(ci, "PROC_MEMINFO", tmp_path / "missing")
    monkeypatch.setattr(ci.os, "cpu_count", lambda: 8)
    assert ci.available_mb() is None
    assert ci.machine_workers(BOTH) == ci.Workers(4, 4)


def test_the_test_groups_get_the_counts_unless_the_caller_chooses(ci, monkeypatch):
    monkeypatch.delenv("PYTEST_WORKERS", raising=False)
    monkeypatch.delenv("VITEST_MAX_WORKERS", raising=False)
    workers = ci.Workers(3, 2)
    assert ci.pytest_env(workers)["PYTEST_XDIST_AUTO_NUM_WORKERS"] == "3"
    assert ci.vitest_env(workers)["VITEST_MAX_WORKERS"] == "2"
    argv = ci.pytest_check().argv
    assert argv[argv.index("-n") + 1] == "auto"
    assert ci.describe_workers(BOTH, workers) == "ci: 3 pytest and 2 vitest workers"
    assert ci.describe_workers({"frontend"}, workers) == "ci: 2 vitest workers"
    monkeypatch.setenv("PYTEST_WORKERS", "5")
    monkeypatch.setenv("VITEST_MAX_WORKERS", "4")
    argv = ci.pytest_check().argv
    assert argv[argv.index("-n") + 1] == "5"
    assert ci.vitest_env(workers)["VITEST_MAX_WORKERS"] == "4"
    assert ci.describe_workers(BOTH, workers) == "ci: 5 pytest and 4 vitest workers"


def test_a_check_run_alone_sizes_its_own_workers(ci, monkeypatch):
    monkeypatch.delenv("VITEST_MAX_WORKERS", raising=False)
    asked = []

    def measured(groups):
        asked.append(groups)
        return ci.Workers(7, 5)

    monkeypatch.setattr(ci, "machine_workers", measured)
    assert ci.vitest_env(None)["VITEST_MAX_WORKERS"] == "5"
    assert ci.pytest_env(None)["PYTEST_XDIST_AUTO_NUM_WORKERS"] == "7"
    assert asked == [{"frontend"}, {"pytest"}]


def test_the_groups_print_and_get_the_worker_counts(ci, monkeypatch, capfd):
    monkeypatch.delenv("PYTEST_WORKERS", raising=False)
    monkeypatch.delenv("VITEST_MAX_WORKERS", raising=False)
    asked = []

    def measured(groups):
        asked.append(groups)
        return ci.Workers(2, 3)

    monkeypatch.setattr(ci, "machine_workers", measured)
    show = "import os; print('vitest', os.environ['VITEST_MAX_WORKERS'])"
    groups = [
        ("frontend", [ci.Check("show", ci.ROOT, [sys.executable, "-c", show], env=ci.vitest_env)]),
        ("repo", [ci.Check("one", ci.ROOT, [sys.executable, "-c", "pass"])]),
    ]
    assert ci.run_groups(groups, False)
    out = capfd.readouterr().out
    assert out.startswith("ci: 3 vitest workers\n")
    assert "--> show\nvitest 3\n" in out
    assert asked == [{"frontend", "repo"}]
    assert ci.run_groups(groups[1:], False)
    assert "workers" not in capfd.readouterr().out
    assert asked == [{"frontend", "repo"}]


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


@pytest.mark.timing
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
    group_results = next(
        step for step in aggregate["steps"] if step.get("name") == "Check the group results"
    )
    check = subprocess.run(
        ["bash", "-e", "-c", group_results["run"]],
        env={**os.environ, "RESULTS": json.dumps(results)},
        capture_output=True,
        text=True,
    )
    assert (check.returncode == 0) == (result == "success")
    if result != "success":
        assert f"pytest: {result}" in check.stdout
