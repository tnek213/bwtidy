"""A script owns its run, while each test process only appends to its own spool file."""

import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest
from devlib import test_history as history


@pytest.fixture
def database(tmp_path, monkeypatch):
    path = tmp_path / "data/history.sqlite"
    for key in (history.RUN, history.SPOOL, "BWTIDY_TEST_HISTORY", "GITHUB_ACTIONS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv(history.DATABASE, str(path))
    monkeypatch.setattr(history, "SPOOLS", tmp_path / "spools")
    yield path
    history.finish_run(1, True)


def query(path, sql):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        return db.execute(sql).fetchall()


def test_database_location(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert history.db_path({}) == tmp_path / ".local/share/bwtidy/test-history.sqlite"
    env = {"XDG_DATA_HOME": str(tmp_path)}
    assert history.db_path(env) == tmp_path / "bwtidy/test-history.sqlite"
    env[history.DATABASE] = "custom.sqlite"
    assert history.db_path(env) == Path.cwd() / "custom.sqlite"


def test_schema_and_newer_database(database, capsys):
    db = history.connect(database)
    assert db is not None
    with closing(db):
        assert db.execute("PRAGMA user_version").fetchone() == (2,)
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert db.execute("PRAGMA busy_timeout").fetchone() == (30000,)
        assert db.execute("PRAGMA foreign_key_list(tests)").fetchone()[2:5] == (
            "runs",
            "run_id",
            "id",
        )
        indexes = db.execute("SELECT name FROM sqlite_master WHERE type='index'")
        assert {name for (name,) in indexes} >= {
            "tests_by_run",
            "tests_by_test",
            "runs_by_start",
            "unlocks_by_run",
        }
        tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        assert {name for (name,) in tables} >= {"runs", "tests", "unlocks"}
        assert db.execute("PRAGMA foreign_key_list(unlocks)").fetchone()[2:5] == (
            "runs",
            "run_id",
            "id",
        )
        db.execute("PRAGMA user_version = 3")
        db.execute("PRAGMA journal_mode = DELETE")
    assert history.connect(database) is None
    assert capsys.readouterr().err.startswith("test-history:")
    assert query(database, "PRAGMA user_version")[0][0] == 3
    assert query(database, "PRAGMA journal_mode")[0][0] == "delete"


def test_a_version_one_database_is_upgraded_to_version_two(database):
    database.parent.mkdir(parents=True)
    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
            CREATE TABLE runs (
                id TEXT PRIMARY KEY, command TEXT, tier TEXT, started_at TEXT, stopped_at TEXT,
                duration_s REAL, result TEXT, exit_code INTEGER, commit_sha TEXT, branch TEXT,
                dirty INTEGER, host TEXT, cores INTEGER, mem_total_mb INTEGER,
                mem_available_mb INTEGER, settings TEXT
            );
            CREATE TABLE tests (
                id INTEGER PRIMARY KEY, run_id TEXT REFERENCES runs(id), suite TEXT, test_id TEXT,
                file TEXT, started_at TEXT, stopped_at TEXT, duration_s REAL, setup_s REAL,
                call_s REAL, teardown_s REAL, status TEXT, skip_reason TEXT, worker TEXT,
                stack INTEGER, attempt INTEGER, fail_info TEXT
            );
            CREATE INDEX tests_by_test ON tests(test_id, suite);
            CREATE INDEX tests_by_run ON tests(run_id);
            CREATE INDEX runs_by_start ON runs(started_at);
            PRAGMA user_version = 1;
            INSERT INTO runs (id) VALUES ('run');
            INSERT INTO tests (run_id, test_id) VALUES ('run', 'one'), ('run', 'two');
        """)
    db = history.connect(database)
    assert db is not None
    with closing(db):
        assert db.execute("PRAGMA user_version").fetchone() == (2,)
        assert db.execute("SELECT id FROM runs").fetchall() == [("run",)]
        assert db.execute("SELECT run_id, test_id FROM tests ORDER BY id").fetchall() == [
            ("run", "one"),
            ("run", "two"),
        ]
        assert db.execute("SELECT id FROM unlocks").fetchall() == []
        assert db.execute("PRAGMA index_info(unlocks_by_run)").fetchone()[2] == "run_id"


@pytest.mark.parametrize(
    ("key", "value"), [("GITHUB_ACTIONS", "true"), ("BWTIDY_TEST_HISTORY", "0")]
)
def test_disabled_leaves_the_command_and_environment_alone(database, monkeypatch, key, value):
    assert history.enabled({})
    monkeypatch.setenv(key, value)
    assert not history.enabled(os.environ)
    assert not history.start_run(["scripts/ci"], "normal", {})
    assert not database.exists()
    env = {key: value, history.SPOOL: "unused"}
    argv = ["pytest"]
    history.attach_recorder(argv, env, "backend")
    assert argv == ["pytest"]
    assert env == {key: value, history.SPOOL: "unused"}


def row(suite="backend", second=1):
    stamp = f"2026-01-01T00:00:0{second}.000+00:00"
    return {
        "suite": suite,
        "test_id": "test_it.py::test_pass",
        "file": "test_it.py",
        "started_at": stamp,
        "stopped_at": stamp,
        "duration_s": 0.0,
        "setup_s": 0.0,
        "call_s": 0.0,
        "teardown_s": 0.0,
        "status": "passed",
        "skip_reason": None,
        "worker": None,
        "stack": None,
        "fail_info": None,
    }


def test_run_joins_and_numbers_attempts_in_start_order(database):
    command = ["scripts/ci", "--tier", "quick"]
    assert history.start_run(command, "quick", {"pytest_workers": 2, "stacks": None})
    run = os.environ[history.RUN]
    assert len(run) == 32
    spool = Path(os.environ[history.SPOOL])
    assert spool == history.SPOOLS / run
    assert os.environ[history.DATABASE] == str(database)
    assert not history.start_run(["scripts/coverage"], None, {})
    assert history.recorded(["scripts/coverage"], None, lambda: 3) == 3
    assert os.environ[history.RUN] == run
    assert query(database, "SELECT result FROM runs")[0][0] is None
    (spool / "a.jsonl").write_text(json.dumps(row(second=2)) + "\n")
    (spool / "b.jsonl").write_text(json.dumps(row()) + "\n" + json.dumps(row("demo")) + "\n")
    history.record_settings(vitest_workers=3)
    assert json.loads(query(database, "SELECT settings FROM runs")[0][0])["vitest_workers"] == 3
    history.finish_run(0, False)
    assert not spool.exists()
    assert history.RUN not in os.environ and history.SPOOL not in os.environ
    [saved] = query(database, "SELECT * FROM runs")
    assert saved["id"] == run and json.loads(saved["command"]) == command
    assert saved["tier"] == "quick" and saved["result"] == "passed" and saved["exit_code"] == 0
    assert saved["duration_s"] >= 0
    assert saved["commit_sha"] and saved["dirty"] in (0, 1)
    assert json.loads(saved["settings"]) == {"pytest_workers": 2, "vitest_workers": 3}
    tests = query(database, "SELECT * FROM tests ORDER BY started_at, suite")
    assert [(r["suite"], r["attempt"]) for r in tests] == [
        ("backend", 1),
        ("demo", 1),
        ("backend", 2),
    ]
    assert all(r["run_id"] == run for r in tests)


def test_another_invocation_recovers_only_abandoned_runs(database, capsys):
    assert history.start_run(["scripts/ci"], "normal", {})
    spool = Path(os.environ[history.SPOOL])
    (spool / "worker.jsonl").write_text(json.dumps(row()) + '\n{"unfinished"')
    with closing(sqlite3.connect(database)) as db:
        history.recover(db)
    assert spool.exists()
    owner = history._owner
    assert owner is not None
    owner.lock.close()
    os.environ.pop(history.RUN)
    os.environ.pop(history.SPOOL)
    assert history.recorded(["scripts/coverage"], None, lambda: 7) == 7
    assert capsys.readouterr().err.startswith("test-history:")
    assert not spool.exists()
    runs = query(database, "SELECT result, exit_code FROM runs ORDER BY rowid")
    assert [tuple(r) for r in runs] == [("interrupted", None), ("failed", 7)]
    assert query(database, "SELECT run_id FROM tests")[0][0] == spool.name


def test_a_history_error_only_warns(database, capsys):
    database.mkdir(parents=True)
    assert history.recorded(["scripts/ci"], "normal", lambda: 5) == 5
    [warning] = capsys.readouterr().err.splitlines()
    assert warning.startswith("test-history:")
    assert history.SPOOL not in os.environ


def test_interrupt_keeps_the_exit_code_and_finishes_the_run(database, load_script, monkeypatch):
    ci = load_script("ci")

    def interrupt(checks):
        raise KeyboardInterrupt

    monkeypatch.setattr(ci, "ensure_deps", interrupt)
    with pytest.raises(KeyboardInterrupt):
        ci.main([])
    [run] = query(database, "SELECT * FROM runs")
    assert run["result"] == "interrupted" and run["exit_code"] == 130


def test_information_requests_do_not_record(database, load_script, monkeypatch):
    ci = load_script("ci")
    monkeypatch.setattr(ci, "quick_checks", lambda: [])
    ci.main(["--changed-groups"])
    ci.main(["--help"])
    load_script("coverage").main(["--help"])
    assert not database.exists()


def _insert_run(db, run_id, host, started_at):
    db.execute(
        """INSERT INTO runs (id, started_at, host) VALUES (?, ?, ?)""",
        (run_id, started_at, host),
    )


def _insert_test(db, run_id, suite, file, duration_s, started_at="2026-01-01T00:00:00+00:00"):
    db.execute(
        """INSERT INTO tests (run_id, suite, test_id, file, started_at, duration_s, status)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (run_id, suite, f"{file}::test", file, started_at, duration_s, "passed"),
    )


def test_measured_integration_durations_use_last_10_runs_per_file(database, monkeypatch):
    monkeypatch.setattr(history.socket, "gethostname", lambda: "thishost")
    db = history.connect(database)
    assert db is not None
    with closing(db), db:
        for n in range(12):
            run_id = f"run-{n}"
            _insert_run(db, run_id, "thishost", f"2026-01-{n + 1:02d}T00:00:00+00:00")
            # Two rows in the same run should be summed.
            _insert_test(db, run_id, "integration", "tests/integration/test_grid.py", float(n))
            _insert_test(db, run_id, "integration", "tests/integration/test_grid.py", 1.0)
        # 11th oldest (n=1) through newest (n=11) are the last 10 runs: sums 2..12
        _insert_run(db, "other-host", "otherhost", "2026-01-20T00:00:00+00:00")
        _insert_test(db, "other-host", "integration", "tests/integration/test_grid.py", 999.0)
        _insert_run(db, "root-run", "thishost", "2026-01-15T00:00:00+00:00")
        _insert_test(db, "root-run", "integration-root", "tests/integration/test_gateway.py", 10.0)
        _insert_test(db, "root-run", "integration-root", "tests/integration/test_gateway.py", 30.0)
    assert history.measured_integration_durations(os.environ) == {
        "test_grid.py": 7.5,
        "test_gateway.py --root": 40.0,
    }


def test_measured_integration_durations_empty_when_missing_disabled_or_corrupt(
    database, monkeypatch, capsys
):
    monkeypatch.setattr(history.socket, "gethostname", lambda: "thishost")
    # Missing database: no warning.
    assert history.measured_integration_durations(os.environ) == {}
    assert capsys.readouterr().err == ""

    monkeypatch.setenv("BWTIDY_TEST_HISTORY", "0")
    assert history.measured_integration_durations(os.environ) == {}
    monkeypatch.delenv("BWTIDY_TEST_HISTORY", raising=False)

    database.parent.mkdir(parents=True, exist_ok=True)
    database.write_bytes(b"not sqlite")
    assert history.measured_integration_durations(os.environ) == {}
    assert "test-history:" in capsys.readouterr().err


def test_ci_and_coverage_attach_recorders_to_their_test_commands(
    database, load_script, monkeypatch
):
    ci = load_script("ci")
    coverage = load_script("coverage")
    assert history.start_run(["scripts/ci"], "deep", {})
    calls = {}

    def record(argv, cwd, env):
        calls[env[history.SUITE]] = argv, env
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(ci.subprocess, "run", record)
    for check in ci.CHECKS:
        if check.suite:
            original = check.argv.copy()
            assert ci.run(check, False, ci.Workers(2, 3)) is None
            assert check.argv == original

    def covered(argv, cwd, env):
        record(argv, cwd, env)
        return 0, ""

    monkeypatch.setattr(coverage, "run_command", covered)
    monkeypatch.setattr(coverage.ci, "machine_workers", lambda groups: ci.Workers(2, 3))
    monkeypatch.setattr(coverage.ci, "ensure_deps", lambda checks: None)
    assert coverage.main([]) == 1
    assert set(calls) == {
        "backend",
        "demo",
        "frontend",
        "backend-coverage",
        "demo-coverage",
        "frontend-coverage",
    }
    for suite, (argv, env) in calls.items():
        assert env[history.RUN] == os.environ[history.RUN]
        assert env[history.SPOOL] == os.environ[history.SPOOL]
        assert env[history.SPOOL] not in " ".join(argv)
        if suite.startswith("frontend"):
            assert "-p" not in argv
        else:
            assert argv[-2:] == ["-p", "bwtidy_test_history"]
            assert env["PYTHONPATH"].split(os.pathsep)[0] == str(history.RECORDER)


EXAMPLES = """
import logging
import os
import sys
import pytest

def test_pass():
    assert os.environ.get("PYTHONPATH") == os.environ.get("ORIGINAL_PATH")

def test_fail():
    print("standard output")
    print("standard error", file=sys.stderr)
    logging.warning("log message")
    assert False

@pytest.fixture
def broken():
    raise RuntimeError("setup failed")

def test_error(broken):
    pass

def test_skip():
    pytest.skip("missing tool")

@pytest.mark.xfail
def test_xfail():
    assert False

@pytest.mark.xfail
def test_xpass():
    pass

def test_long():
    print("start" + "€" * 30000 + "end")
    assert False
"""


def run_pytest(spool, code, workers=0):
    (spool / "test_sample.py").write_text(code)
    env = {**os.environ, history.SPOOL: str(spool), "BWTIDY_STACK": "2"}
    env.pop("PYTEST_XDIST_WORKER", None)
    if workers:
        env["PYTHONPATH"] = env["ORIGINAL_PATH"] = str(spool)
    else:
        env.pop("PYTHONPATH", None)
    argv = [sys.executable, "-m", "pytest", "-n", str(workers)]
    history.attach_recorder(argv, env, "sample")
    result = subprocess.run(argv, env=env, cwd=spool, capture_output=True, text=True, timeout=90)
    lines = [
        line
        for path in spool.glob("pytest-sample-*.jsonl")
        for line in path.read_text().splitlines()
    ]
    return result, [json.loads(line) for line in lines]


@pytest.mark.parametrize("workers", [0, 2])
def test_pytest_writes_each_test_once_with_its_phases_and_failure(database, tmp_path, workers):
    result, records = run_pytest(tmp_path, EXAMPLES, workers)
    assert result.returncode == 1, result.stderr
    assert len(records) == 7
    by_name = {r["test_id"].split("::")[-1]: r for r in records}
    assert {name: r["status"] for name, r in by_name.items()} == {
        "test_pass": "passed",
        "test_fail": "failed",
        "test_error": "error",
        "test_skip": "skipped",
        "test_xfail": "xfailed",
        "test_xpass": "xpassed",
        "test_long": "failed",
    }
    for record in records:
        assert record["file"] == "test_sample.py" and record["stack"] == 2
        assert record["worker"] in ({"gw0", "gw1"} if workers else {None})
        assert record["duration_s"] == sum(record[k] for k in ("setup_s", "call_s", "teardown_s"))
        assert datetime.fromisoformat(record["started_at"]) <= datetime.fromisoformat(
            record["stopped_at"]
        )
    assert by_name["test_skip"]["skip_reason"] == "missing tool"
    assert by_name["test_pass"]["fail_info"] is None
    info = by_name["test_fail"]["fail_info"]
    for part in (
        "assert False",
        "Captured stdout",
        "Captured stderr",
        "Captured log",
        "log message",
    ):
        assert part in info
    large = by_name["test_long"]["fail_info"]
    assert 65000 < len(large.encode()) <= 65536
    assert "start€" in large and " bytes cut ...\n" in large and "€end" in large


def test_pytest_records_an_interrupted_test(database, tmp_path):
    result, records = run_pytest(tmp_path, "def test_stop():\n    raise KeyboardInterrupt\n")
    assert result.returncode == 2
    [record] = records
    assert record["status"] == "interrupted"
    assert record["fail_info"] is None


DEV = "vaultwarden/dev@bwtidy.test"
OTHER = "vaultwarden/other@bwtidy.test"


def session(stamp: str, account: str, what: str, method: str = "POST") -> str:
    return (
        f"2026-12-08 {stamp} INFO bwtidy.gateway.proxy {method} /api/session for {account} {what}"
    )


def test_unlocks_after_the_last_marker_are_paired_in_order_per_account(monkeypatch):
    log = "\n".join(
        [
            "=== 2026-12-08 20:00:00 +0000 scripts/e2e",
            session("20:00:00,000", DEV, "starts"),
            session("20:00:09,000", DEV, "answered 200"),
            "=== 2026-12-08 21:00:00 scripts/e2e",
            session("21:00:00,000", DEV, "starts"),
            session("21:00:00,500", OTHER, "starts"),
            session("21:00:01,000", DEV, "starts"),
            session("21:00:01,500", OTHER, "answered 401"),
            session("21:00:02,000", DEV, "answered 200"),
            session("21:00:03,000", DEV, "starts", "DELETE"),
            session("21:00:04,000", DEV, "answered 204", "DELETE"),
            session("21:00:05,000", DEV, "answered 200"),
            session("21:00:06,000", DEV, "starts"),
        ]
    )
    try:
        with monkeypatch.context() as local:
            local.setenv("TZ", "UTC-1")
            time.tzset()
            records = history.parse_unlocks(log, "e2e", 1)
    finally:
        time.tzset()
    assert [(row["duration_s"], row["status"]) for row in records] == [
        (2.0, 200),
        (1.0, 401),
        (4.0, 200),
        (None, None),
    ]
    assert [row["started_at"] for row in records] == [
        "2026-12-08T20:00:00.000+00:00",
        "2026-12-08T20:00:00.500+00:00",
        "2026-12-08T20:00:01.000+00:00",
        "2026-12-08T20:00:06.000+00:00",
    ]
    assert [row["stopped_at"] for row in records] == [
        "2026-12-08T20:00:02.000+00:00",
        "2026-12-08T20:00:01.500+00:00",
        "2026-12-08T20:00:05.000+00:00",
        None,
    ]
    assert DEV not in json.dumps(records) and OTHER not in json.dumps(records)


def test_an_empty_log_has_no_unlocks():
    assert history.parse_unlocks("", "e2e", 1) == []


def test_finish_run_ingests_tests_and_unlocks(database):
    assert history.start_run(["scripts/docs-shots"], None, {})
    spool = Path(os.environ[history.SPOOL])
    (spool / "pytest-docs-1.jsonl").write_text(json.dumps(row("docs")) + "\n")
    log = "\n".join(
        [
            "=== 2026-12-08 21:00:00 +0100 scripts/e2e",
            session("21:00:00,000", DEV, "starts"),
            session("21:00:02,000", DEV, "answered 200"),
            session("21:00:03,000", OTHER, "starts"),
        ]
    )
    records = history.parse_unlocks(log, "docs", 2)
    (spool / "unlocks-docs-1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    history.finish_run(0, False)
    assert query(database, "SELECT run_id FROM tests")[0][0] == spool.name
    answered, pending = query(database, "SELECT * FROM unlocks ORDER BY id")
    assert dict(answered) == {
        "id": 1,
        "run_id": spool.name,
        "suite": "docs",
        "stack": 2,
        "started_at": "2026-12-08T20:00:00.000+00:00",
        "stopped_at": "2026-12-08T20:00:02.000+00:00",
        "duration_s": 2.0,
        "status": 200,
    }
    assert pending["stopped_at"] is pending["duration_s"] is pending["status"] is None
    assert not spool.exists()


def test_a_broken_unlock_file_warns_and_keeps_the_tests(database, capsys):
    assert history.start_run(["scripts/e2e"], None, {})
    spool = Path(os.environ[history.SPOOL])
    (spool / "pytest-e2e-1.jsonl").write_text(json.dumps(row("e2e")) + "\n")
    (spool / "unlocks-e2e-1.jsonl").write_text('{}\n{"suite": "e2e"\n')
    history.finish_run(0, False)
    [warning] = capsys.readouterr().err.splitlines()
    assert warning.startswith("test-history:")
    assert query(database, "SELECT count(*) FROM unlocks")[0][0] == 0
    assert query(database, "SELECT run_id FROM tests")[0][0] == spool.name
