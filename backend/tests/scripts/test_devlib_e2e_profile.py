import json
from datetime import datetime
from pathlib import Path

from devlib import e2e_profile

META = {"commit": "abc", "stacks": [1, 2], "cpus": 4, "wall_s": 10.0, "exit_code": 1}


def phase(nodeid, when, duration, outcome="passed", worker="gw0"):
    return {
        "nodeid": nodeid,
        "when": when,
        "duration": duration,
        "outcome": outcome,
        "worker": worker,
    }


def write_phases(directory: Path, worker: str, phases: list[dict]) -> None:
    lines = [json.dumps(p) for p in phases]
    (directory / f"phases-{worker}.jsonl").write_text("\n".join(lines) + "\n")


def two_workers(directory: Path) -> None:
    write_phases(
        directory,
        "gw0",
        [
            phase("tests/e2e/test_a.py::test_one", "setup", 3.0),
            phase("tests/e2e/test_a.py::test_one", "call", 1.0),
            phase("tests/e2e/test_a.py::test_one", "teardown", 0.5),
            phase("tests/e2e/test_a.py::test_two", "setup", 2.0),
            phase("tests/e2e/test_a.py::test_two", "call", 4.0, "failed"),
            phase("tests/e2e/test_a.py::test_two", "teardown", 0.25),
        ],
    )
    write_phases(
        directory,
        "gw1",
        [
            phase("tests/e2e/test_b.py::test_big[x]", "setup", 1.0, worker="gw1"),
            phase("tests/e2e/test_b.py::test_big[x]", "call", 30.0, worker="gw1"),
            phase("tests/e2e/test_b.py::test_big[x]", "teardown", 0.0, worker="gw1"),
            phase("tests/e2e/test_b.py::test_skip", "setup", 0.1, "skipped", "gw1"),
            phase("tests/e2e/test_b.py::test_skip", "teardown", 0.0, worker="gw1"),
        ],
    )


def test_the_files_of_two_workers_are_summed_counted_and_ordered(tmp_path):
    two_workers(tmp_path)
    rows = e2e_profile.files(e2e_profile.read_phases(tmp_path))
    assert [row["file"] for row in rows] == ["tests/e2e/test_b.py", "tests/e2e/test_a.py"]
    b, a = rows
    assert (b["tests"], b["passed"], b["failed"], b["skipped"]) == (2, 1, 0, 1)
    assert (b["setup_s"], b["call_s"], b["teardown_s"], b["total_s"]) == (1.1, 30.0, 0.0, 31.1)
    assert (a["tests"], a["passed"], a["failed"], a["skipped"]) == (2, 1, 1, 0)
    assert (a["setup_s"], a["call_s"], a["teardown_s"], a["total_s"]) == (5.0, 5.0, 0.75, 10.75)


def test_the_slowest_phases_come_first_and_stop_at_thirty():
    phases = [phase(f"tests/e2e/test_a.py::test_{n}", "call", float(n)) for n in range(40)]
    slowest = e2e_profile.slowest(phases)
    assert len(slowest) == 30
    assert slowest[0] == {"nodeid": "tests/e2e/test_a.py::test_39", "when": "call", "seconds": 39.0}
    assert slowest[-1]["seconds"] == 10.0


def test_the_shares_of_the_phases_add_up(tmp_path):
    two_workers(tmp_path)
    shares = e2e_profile.shares(e2e_profile.read_phases(tmp_path))
    assert shares["setup"]["seconds"] == 6.1
    assert shares["call"]["seconds"] == 35.0
    assert round(sum(share["share"] for share in shares.values()), 3) == 1.0


DEV = "vaultwarden/dev@bwtidy.test"
OTHER = "vaultwarden/other@bwtidy.test"


def session(time: str, account: str, what: str, method: str = "POST") -> str:
    return f"2026-12-08 {time} INFO bwtidy.gateway.proxy {method} /api/session for {account} {what}"


LOG = "\n".join(
    [
        session("20:00:00,000", DEV, "starts"),
        session("20:00:09,000", DEV, "answered 200"),
        "",
        "=== 2026-12-08 22:00:00 +0100 scripts/e2e",
        session("21:00:00,000", DEV, "starts"),
        session("21:00:00,500", OTHER, "starts"),
        '2026-12-08 21:00:01,000 INFO:     192.168.1.1:1 - "POST /api/session HTTP/1.1" 200 OK',
        session("21:00:01,500", OTHER, "answered 401"),
        session("21:00:02,000", DEV, "answered 200"),
        session("21:00:03,000", DEV, "starts", "DELETE"),
        session("21:00:04,000", DEV, "answered 204", "DELETE"),
        session("21:00:05,000", DEV, "starts"),
        session("21:00:09,000", DEV, "answered 200"),
    ]
)


def test_only_this_runs_unlocks_count_paired_per_account(tmp_path):
    log = tmp_path / "backend.log"
    log.write_text(LOG)
    starts, seconds = e2e_profile.unlock_seconds(e2e_profile.this_run(LOG))
    assert starts == 3
    assert seconds == [1.0, 2.0, 4.0]
    assert e2e_profile.unlocks({2: log}) == {
        "2": {"count": 3, "answered": 3, "total_s": 7.0, "median_s": 2.0, "max_s": 4.0}
    }


def test_a_missing_log_has_no_unlocks(tmp_path):
    assert e2e_profile.unlocks({1: tmp_path / "none.log"})["1"]["count"] == 0


def test_the_summary_files_hold_the_file_table(tmp_path):
    two_workers(tmp_path)
    log = tmp_path / "backend.log"
    log.write_text(LOG)
    data = e2e_profile.write_summary(tmp_path, {1: log}, META)
    assert data["tests"] == 4
    assert json.loads((tmp_path / "summary.json").read_text())["meta"] == META
    md = (tmp_path / "summary.md").read_text()
    assert "| tests/e2e/test_b.py | 2 | 1 | 0 | 1 | 1.1 | 30.0 | 0.0 | 31.1 |" in md
    assert "| tests/e2e/test_a.py | 2 | 1 | 1 | 0 | 5.0 | 5.0 | 0.75 | 10.75 |" in md
    assert md.index("test_b.py |") < md.index("test_a.py |")


def test_missing_phases_give_a_summary_with_no_tests(tmp_path):
    data = e2e_profile.write_summary(tmp_path / "run", {1: tmp_path / "none.log"}, META)
    assert data["tests"] == 0
    assert data["files"] == []
    assert "## Files" in (tmp_path / "run" / "summary.md").read_text()


def test_the_run_directory_is_stamped_with_the_local_start_time(tmp_path):
    path = e2e_profile.run_dir(tmp_path, datetime(2026, 12, 8, 9, 5, 7))
    assert path == tmp_path / ".cache" / "e2e-profile" / "20261208-090507"


def test_memory_reads_total_and_available(tmp_path):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:       16000 kB\nMemFree: 1 kB\nMemAvailable:   8000 kB\n")
    assert e2e_profile.memory(meminfo) == {"MemTotal": 16000, "MemAvailable": 8000}
    assert e2e_profile.memory(tmp_path / "none") == {"MemTotal": None, "MemAvailable": None}
