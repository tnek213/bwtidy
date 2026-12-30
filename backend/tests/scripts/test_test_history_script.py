import json
from contextlib import closing
from pathlib import Path

import pytest
from devlib import test_history as history


def insert_run(db, **row):
    defaults = {
        "id": "run1",
        "command": json.dumps(["scripts/ci", "--tier", "normal"]),
        "tier": "normal",
        "started_at": "2026-12-20T10:00:00.000+00:00",
        "stopped_at": "2026-12-20T10:10:00.000+00:00",
        "duration_s": 600.0,
        "result": "passed",
        "exit_code": 0,
        "commit_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "branch": "main",
        "dirty": 0,
        "host": "alpha",
        "cores": 8,
        "mem_total_mb": 16000,
        "mem_available_mb": 8000,
        "settings": "{}",
    }
    defaults.update(row)
    db.execute(
        """
        INSERT INTO runs (id, command, tier, started_at, stopped_at, duration_s, result,
                          exit_code, commit_sha, branch, dirty, host, cores, mem_total_mb,
                          mem_available_mb, settings)
        VALUES (:id, :command, :tier, :started_at, :stopped_at, :duration_s, :result,
                :exit_code, :commit_sha, :branch, :dirty, :host, :cores, :mem_total_mb,
                :mem_available_mb, :settings)
        """,
        defaults,
    )


def insert_test(db, **row):
    defaults = {
        "run_id": "run1",
        "suite": "backend",
        "test_id": "tests/unit/test_a.py::test_one",
        "file": "tests/unit/test_a.py",
        "started_at": "2026-12-20T10:00:01.000+00:00",
        "stopped_at": "2026-12-20T10:00:02.000+00:00",
        "duration_s": 1.0,
        "setup_s": 0.1,
        "call_s": 0.8,
        "teardown_s": 0.1,
        "status": "passed",
        "skip_reason": None,
        "worker": "gw0",
        "stack": None,
        "attempt": 1,
        "fail_info": None,
    }
    defaults.update(row)
    db.execute(
        """
        INSERT INTO tests (run_id, suite, test_id, file, started_at, stopped_at, duration_s,
                           setup_s, call_s, teardown_s, status, skip_reason, worker, stack,
                           attempt, fail_info)
        VALUES (:run_id, :suite, :test_id, :file, :started_at, :stopped_at, :duration_s,
                :setup_s, :call_s, :teardown_s, :status, :skip_reason, :worker, :stack,
                :attempt, :fail_info)
        """,
        defaults,
    )


def insert_unlock(db, **row):
    defaults = {
        "run_id": "run1",
        "suite": "e2e",
        "stack": 1,
        "started_at": "2026-12-20T10:00:00.000+00:00",
        "stopped_at": "2026-12-20T10:00:01.000+00:00",
        "duration_s": 1.0,
        "status": 200,
    }
    defaults.update(row)
    db.execute(
        """
        INSERT INTO unlocks (run_id, suite, stack, started_at, stopped_at, duration_s, status)
        VALUES (:run_id, :suite, :stack, :started_at, :stopped_at, :duration_s, :status)
        """,
        defaults,
    )


@pytest.fixture
def script(load_script):
    return load_script("test-history")


@pytest.fixture
def database(tmp_path, monkeypatch):
    path = tmp_path / "history.sqlite"
    monkeypatch.setenv(history.DATABASE, str(path))
    db = history.connect(path)
    assert db is not None
    with closing(db):
        # run1: alpha, recent, clean, commit A
        insert_run(
            db,
            id="run1",
            started_at="2026-12-20T10:00:00.000+00:00",
            commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            dirty=0,
            host="alpha",
            result="passed",
            duration_s=100.0,
        )
        # run2: alpha, recent, clean, commit A (same commit as run1)
        insert_run(
            db,
            id="run2",
            started_at="2026-12-21T10:00:00.000+00:00",
            commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            dirty=0,
            host="alpha",
            result="failed",
            duration_s=120.0,
        )
        # run3: beta, recent, clean, commit B
        insert_run(
            db,
            id="run3",
            started_at="2026-12-22T10:00:00.000+00:00",
            commit_sha="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            dirty=0,
            host="beta",
            result="passed",
            duration_s=90.0,
        )

        # slowest data (passed rows only count)
        # test_one: run1 1.0s, run2 3.0s, run3 2.0s (beta) -> median 2.0, p90 2.8, max 3.0
        insert_test(
            db,
            run_id="run1",
            suite="backend",
            test_id="tests/unit/test_a.py::test_one",
            file="tests/unit/test_a.py",
            started_at="2026-12-20T10:00:01.000+00:00",
            duration_s=1.0,
            setup_s=0.1,
            call_s=0.8,
            teardown_s=0.1,
            status="passed",
        )
        insert_test(
            db,
            run_id="run2",
            suite="backend",
            test_id="tests/unit/test_a.py::test_one",
            file="tests/unit/test_a.py",
            started_at="2026-12-21T10:00:01.000+00:00",
            duration_s=3.0,
            setup_s=0.2,
            call_s=2.6,
            teardown_s=0.2,
            status="passed",
        )
        insert_test(
            db,
            run_id="run3",
            suite="backend",
            test_id="tests/unit/test_a.py::test_one",
            file="tests/unit/test_a.py",
            started_at="2026-12-22T10:00:01.000+00:00",
            duration_s=2.0,
            setup_s=0.3,
            call_s=1.5,
            teardown_s=0.2,
            status="passed",
        )
        # test_two: run1 5.0s, run2 failed (should not count), run3 7.0s
        insert_test(
            db,
            run_id="run1",
            suite="backend",
            test_id="tests/unit/test_a.py::test_two",
            file="tests/unit/test_a.py",
            started_at="2026-12-20T10:00:02.000+00:00",
            duration_s=5.0,
            setup_s=1.0,
            call_s=3.5,
            teardown_s=0.5,
            status="passed",
        )
        insert_test(
            db,
            run_id="run2",
            suite="backend",
            test_id="tests/unit/test_a.py::test_two",
            file="tests/unit/test_a.py",
            started_at="2026-12-21T10:00:02.000+00:00",
            duration_s=99.0,
            setup_s=9.0,
            call_s=80.0,
            teardown_s=10.0,
            status="failed",
            fail_info="FAILURE OUTPUT TWO",
        )
        insert_test(
            db,
            run_id="run3",
            suite="backend",
            test_id="tests/unit/test_a.py::test_two",
            file="tests/unit/test_a.py",
            started_at="2026-12-22T10:00:02.000+00:00",
            duration_s=7.0,
            setup_s=2.0,
            call_s=4.0,
            teardown_s=1.0,
            status="passed",
        )
        # another file/suite for suite filter
        insert_test(
            db,
            run_id="run1",
            suite="frontend",
            test_id="src/App.test.tsx > renders",
            file="src/App.test.tsx",
            started_at="2026-12-20T10:00:03.000+00:00",
            duration_s=0.5,
            setup_s=None,
            call_s=None,
            teardown_s=None,
            status="passed",
        )
        # a skipped test (should not count in slowest/files/setup)
        insert_test(
            db,
            run_id="run1",
            suite="backend",
            test_id="tests/unit/test_a.py::test_skip",
            file="tests/unit/test_a.py",
            started_at="2026-12-20T10:00:04.000+00:00",
            duration_s=0.0,
            setup_s=0.0,
            call_s=0.0,
            teardown_s=0.0,
            status="skipped",
        )

        # flaky: test_flaky passed in run1 and failed in run2 on same commit A, clean
        insert_test(
            db,
            run_id="run1",
            suite="backend",
            test_id="tests/unit/test_b.py::test_flaky",
            file="tests/unit/test_b.py",
            started_at="2026-12-20T10:00:05.000+00:00",
            duration_s=1.0,
            setup_s=0.1,
            call_s=0.8,
            teardown_s=0.1,
            status="passed",
        )
        insert_test(
            db,
            run_id="run2",
            suite="backend",
            test_id="tests/unit/test_b.py::test_flaky",
            file="tests/unit/test_b.py",
            started_at="2026-12-21T10:00:05.000+00:00",
            duration_s=1.0,
            setup_s=0.1,
            call_s=0.8,
            teardown_s=0.1,
            status="failed",
            fail_info="FLAKY FAIL",
        )
        # same test also fails on dirty run -> should not count as flaky source (dirty run ignored)
        insert_run(
            db,
            id="run_dirty",
            started_at="2026-12-21T11:00:00.000+00:00",
            commit_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            dirty=1,
            host="alpha",
            result="failed",
            duration_s=10.0,
        )
        insert_test(
            db,
            run_id="run_dirty",
            suite="backend",
            test_id="tests/unit/test_b.py::test_flaky",
            file="tests/unit/test_b.py",
            started_at="2026-12-21T11:00:05.000+00:00",
            duration_s=1.0,
            setup_s=0.1,
            call_s=0.8,
            teardown_s=0.1,
            status="failed",
            fail_info="DIRTY FAIL",
        )
        # passed+failed but on different commits -> not flaky
        insert_test(
            db,
            run_id="run3",
            suite="backend",
            test_id="tests/unit/test_b.py::test_flaky",
            file="tests/unit/test_b.py",
            started_at="2026-12-22T10:00:05.000+00:00",
            duration_s=1.0,
            setup_s=0.1,
            call_s=0.8,
            teardown_s=0.1,
            status="failed",
            fail_info="OTHER COMMIT FAIL",
        )

        # unlocks
        insert_unlock(
            db,
            run_id="run1",
            suite="e2e",
            stack=1,
            started_at="2026-12-20T10:00:00.000+00:00",
            stopped_at="2026-12-20T10:00:01.000+00:00",
            duration_s=1.0,
            status=200,
        )
        insert_unlock(
            db,
            run_id="run1",
            suite="e2e",
            stack=1,
            started_at="2026-12-20T10:00:02.000+00:00",
            stopped_at="2026-12-20T10:00:05.000+00:00",
            duration_s=3.0,
            status=200,
        )
        # unanswered unlock (null duration_s)
        insert_unlock(
            db,
            run_id="run1",
            suite="e2e",
            stack=1,
            started_at="2026-12-20T10:00:06.000+00:00",
            stopped_at=None,
            duration_s=None,
            status=None,
        )
        insert_unlock(
            db,
            run_id="run1",
            suite="e2e",
            stack=2,
            started_at="2026-12-20T10:00:01.000+00:00",
            stopped_at="2026-12-20T10:00:03.000+00:00",
            duration_s=2.0,
            status=200,
        )
        insert_unlock(
            db,
            run_id="run3",
            suite="e2e",
            stack=1,
            started_at="2026-12-22T10:00:00.000+00:00",
            stopped_at="2026-12-22T10:00:02.000+00:00",
            duration_s=2.0,
            status=200,
        )
        db.commit()
    return path


def run(script, database, *args):
    return script.main(["--help"]) if args == ("--help",) else script.main(list(args))


def snapshot(path: Path) -> tuple[bytes, int]:
    stat = path.stat()
    return path.read_bytes(), stat.st_mtime_ns


def test_help(script, capsys):
    assert script.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "scripts/test-history" in out
    assert "slowest" in out


def test_missing_database_exits_1(script, tmp_path, capsys, monkeypatch):
    missing = tmp_path / "nope.sqlite"
    monkeypatch.setenv(history.DATABASE, str(missing))
    with pytest.raises(SystemExit) as err:
        script.main(["runs"])
    assert err.value.code == 1
    err_out = capsys.readouterr().err
    assert str(missing) in err_out
    assert not missing.exists()


def test_database_unchanged_after_commands(script, database, capsys, monkeypatch):
    monkeypatch.setenv(history.DATABASE, str(database))
    before = snapshot(database)
    # run a few commands
    assert script.main(["runs", "--host", "any"]) == 0
    assert script.main(["slowest", "--host", "any"]) == 0
    assert script.main(["files", "--host", "any"]) == 0
    assert script.main(["setup", "--host", "any"]) == 0
    assert script.main(["flaky", "--host", "any"]) == 0
    assert script.main(["show", "tests/unit/test_a.py::test_one", "--host", "any"]) == 0
    assert script.main(["failures", "run2", "--host", "any"]) == 0
    assert script.main(["unlocks", "--host", "any"]) == 0
    capsys.readouterr()
    assert snapshot(database) == before


def test_slowest_orders_by_median_and_honors_filters(script, database, capsys, monkeypatch):
    monkeypatch.setenv(history.DATABASE, str(database))
    # all hosts, median
    assert script.main(["slowest", "--host", "any", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    # test_two passed in run1 (5.0) and run3 (7.0), failed in run2 (not counted) => median 6.0
    # test_one passed in all three => median 2.0
    # frontend test is 0.5
    assert [r["test_id"] for r in rows] == [
        "tests/unit/test_a.py::test_two",
        "tests/unit/test_a.py::test_one",
        "tests/unit/test_b.py::test_flaky",
        "src/App.test.tsx > renders",
    ]
    by_id = {r["test_id"]: r for r in rows}
    two = by_id["tests/unit/test_a.py::test_two"]
    assert two["runs"] == 2
    assert two["median_s"] == 6.0
    assert two["max_s"] == 7.0
    # p90 of [5.0,7.0] with n=10 inclusive
    import statistics

    assert two["p90_s"] == round(statistics.quantiles([5.0, 7.0], n=10, method="inclusive")[8], 6)
    one = by_id["tests/unit/test_a.py::test_one"]
    assert one["runs"] == 3
    assert one["median_s"] == 2.0
    assert one["max_s"] == 3.0
    assert one["p90_s"] == round(
        statistics.quantiles([1.0, 2.0, 3.0], n=10, method="inclusive")[8], 6
    )

    # sort by p90
    assert script.main(["slowest", "--host", "any", "--stat", "p90", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["test_id"] == "tests/unit/test_a.py::test_two"

    # sort by max
    assert script.main(["slowest", "--host", "any", "--stat", "max", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["test_id"] == "tests/unit/test_a.py::test_two"

    # host filter (alpha only) => test_one sees 1.0,3.0 median 2.0; test_two sees 5.0 only
    assert script.main(["slowest", "--host", "alpha", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    ids = {r["test_id"] for r in rows}
    assert "tests/unit/test_a.py::test_one" in ids
    two = {r["test_id"]: r for r in rows}["tests/unit/test_a.py::test_two"]
    assert two["runs"] == 1
    assert two["median_s"] == 5.0

    # suite filter
    assert script.main(["slowest", "--host", "any", "--suite", "frontend", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["test_id"] for r in rows] == ["src/App.test.tsx > renders"]

    # min-runs
    assert script.main(["slowest", "--host", "any", "--min-runs", "3", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["test_id"] for r in rows] == ["tests/unit/test_a.py::test_one"]

    # phase
    assert script.main(["slowest", "--host", "any", "--phase", "setup", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    by_id = {r["test_id"]: r for r in rows}
    # test_two setup values: 1.0 (run1), 2.0 (run3) => median 1.5
    assert by_id["tests/unit/test_a.py::test_two"]["median_s"] == 1.5
    # test_one setup: 0.1,0.2,0.3 => median 0.2
    assert by_id["tests/unit/test_a.py::test_one"]["median_s"] == 0.2

    # since (exclude old? all our runs are recent, so use a very small window)
    assert script.main(["slowest", "--host", "any", "--since", "1", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows == []


def test_files_sums_per_run_then_median(script, database, capsys, monkeypatch):
    monkeypatch.setenv(history.DATABASE, str(database))
    assert script.main(["files", "--host", "any", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    by_key = {(r["suite"], r["file"]): r for r in rows}
    # test_a.py in run1: test_one 1.0 + test_two 5.0 + test_skip is skipped (not counted) = 6.0
    # run2: test_one 3.0 (test_two failed, not counted) = 3.0
    # run3: test_one 2.0 + test_two 7.0 = 9.0
    # median of [6.0,3.0,9.0] = 6.0
    a = by_key[("backend", "tests/unit/test_a.py")]
    assert a["runs"] == 3
    assert a["median_s"] == 6.0
    assert a["max_s"] == 9.0
    import statistics

    assert a["p90_s"] == round(
        statistics.quantiles([3.0, 6.0, 9.0], n=10, method="inclusive")[8], 6
    )
    # test_b.py only has passed in run1 (1.0)
    b = by_key[("backend", "tests/unit/test_b.py")]
    assert b["runs"] == 1
    assert b["median_s"] == 1.0

    # suite filter
    assert script.main(["files", "--host", "any", "--suite", "frontend", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1
    assert rows[0]["file"] == "src/App.test.tsx"

    # stat sort
    assert script.main(["files", "--host", "any", "--stat", "max", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["file"] == "tests/unit/test_a.py"


def test_setup_ranks_by_summed_setup(script, database, capsys, monkeypatch):
    monkeypatch.setenv(history.DATABASE, str(database))
    assert script.main(["setup", "--host", "any", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    # test_a.py setup sums: run1 1.1, run2 0.2 (test_two failed), run3 2.3
    # median of [1.1,0.2,2.3] = 1.1
    assert rows[0]["file"] == "tests/unit/test_a.py"
    assert rows[0]["median_setup_s"] == 1.1
    # frontend has no setup_s (None) so it should not appear
    assert all(r["file"] != "src/App.test.tsx" for r in rows)

    # host filter
    assert script.main(["setup", "--host", "beta", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    # beta run3 only: test_a.py setup sum = 0.3+2.0 = 2.3
    a = [r for r in rows if r["file"] == "tests/unit/test_a.py"][0]
    assert a["median_setup_s"] == 2.3


def test_flaky_finds_same_commit_clean_only(script, database, capsys, monkeypatch):
    monkeypatch.setenv(history.DATABASE, str(database))
    assert script.main(["flaky", "--host", "any", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    # test_flaky passed in run1 and failed in run2 on same commit A (clean) -> flaky
    # test_two also passed in run1 and failed in run2 on same commit A (clean) -> flaky
    # dirty run ignored, different-commit failure does not pair with run1 pass
    by_id = {r["test_id"]: r for r in rows}
    assert "tests/unit/test_b.py::test_flaky" in by_id
    assert "tests/unit/test_a.py::test_two" in by_id
    row = by_id["tests/unit/test_b.py::test_flaky"]
    assert row["suite"] == "backend"
    assert row["commit"] == "aaaaaaaaaa"
    assert row["passed"] == 1
    assert row["failed"] == 1
    assert row["last_failed_run_id"] == "run2"
    assert "2026-12-21" in row["last_failed_started_at"]
    # a test that only failed on a dirty run or on a different commit is not listed alone
    assert "tests/unit/test_a.py::test_one" not in by_id

    # host filter beta only -> no flaky (beta has only a fail on commit B)
    assert script.main(["flaky", "--host", "beta", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows == []


def test_failures_default_latest_failed_run(script, database, capsys, monkeypatch):
    monkeypatch.setenv(history.DATABASE, str(database))
    # default: latest failed run is run_dirty (started 2026-12-21T11:00:00) which is failed
    # but wait - run_dirty has result failed and started later than run2
    assert script.main(["failures", "--host", "any"]) == 0
    out = capsys.readouterr().out
    assert "DIRTY FAIL" in out

    # specific run
    assert script.main(["failures", "run2", "--host", "any"]) == 0
    out = capsys.readouterr().out
    assert "FAILURE OUTPUT TWO" in out
    assert "FLAKY FAIL" in out

    # json
    assert script.main(["failures", "run2", "--host", "any", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    ids = [r["test_id"] for r in rows]
    assert "tests/unit/test_a.py::test_two" in ids
    assert "tests/unit/test_b.py::test_flaky" in ids
    assert all(r["fail_info"] for r in rows)


def test_unlocks_sums_per_run_and_stack(script, database, capsys, monkeypatch):
    monkeypatch.setenv(history.DATABASE, str(database))
    assert script.main(["unlocks", "--host", "any", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    # run3 is latest (2026-12-22), then run1 (2026-12-20)
    # run3 stack 1: 1 row, answered 1, total 2.0
    # run1 stack 1: 3 rows, answered 2 (one null), total 4.0, median 2.0, max 3.0
    # run1 stack 2: 1 row, answered 1, total 2.0
    assert rows[0]["run_id"] == "run3"
    assert rows[0]["stack"] == 1
    assert rows[0]["count"] == 1
    assert rows[0]["answered"] == 1
    assert rows[0]["total_s"] == 2.0

    run1_stack1 = [r for r in rows if r["run_id"] == "run1" and r["stack"] == 1][0]
    assert run1_stack1["count"] == 3
    assert run1_stack1["answered"] == 2
    assert run1_stack1["total_s"] == 4.0
    assert run1_stack1["median_s"] == 2.0
    assert run1_stack1["max_s"] == 3.0

    run1_stack2 = [r for r in rows if r["run_id"] == "run1" and r["stack"] == 2][0]
    assert run1_stack2["count"] == 1
    assert run1_stack2["answered"] == 1

    # host filter
    assert script.main(["unlocks", "--host", "beta", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert all(r["run_id"] == "run3" for r in rows)

    # suite filter (all are e2e)
    assert script.main(["unlocks", "--host", "any", "--suite", "nope", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows == []

    # since filter
    assert script.main(["unlocks", "--host", "any", "--since", "1", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows == []


def test_runs_command(script, database, capsys, monkeypatch):
    monkeypatch.setenv(history.DATABASE, str(database))
    assert script.main(["runs", "--host", "any", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    # latest first
    assert rows[0]["id"] == "run3" or rows[0]["started_at"].startswith("2026-12-22")
    ids = [r["id"] for r in rows]
    assert "run1" in ids
    assert "run2" in ids
    assert "run3" in ids
    # fields present
    r1 = [r for r in rows if r["id"] == "run1"][0]
    assert r1["commit"] == "aaaaaaaaaa"
    assert r1["host"] == "alpha"
    assert r1["result"] == "passed"

    # host filter
    assert script.main(["runs", "--host", "beta", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["id"] for r in rows] == ["run3"]


def test_show_command(script, database, capsys, monkeypatch):
    monkeypatch.setenv(history.DATABASE, str(database))
    assert script.main(["show", "tests/unit/test_a.py::test_one", "--host", "any", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 3
    # latest first
    assert rows[0]["run_id"] == "run3"
    assert rows[0]["status"] == "passed"
    assert rows[0]["duration_s"] == 2.0

    # limit
    assert (
        script.main(
            ["show", "tests/unit/test_a.py::test_one", "--host", "any", "--limit", "1", "--json"]
        )
        == 0
    )
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1
