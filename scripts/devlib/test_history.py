"""Local test history shared by worktrees. Only the script that starts a run writes SQLite."""

import fcntl
import json
import os
import re
import shutil
import socket
import sqlite3
import statistics
import sys
import time
import uuid
from collections import Counter
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

from devlib import git
from devlib.paths import ROOT

DATABASE = "BWTIDY_TEST_HISTORY_DB"
RUN = "BWTIDY_TEST_HISTORY_RUN"
SPOOL = "BWTIDY_TEST_HISTORY_SPOOL"
SUITE = "BWTIDY_TEST_HISTORY_SUITE"
SPOOLS = ROOT / "backend/.test-history"
RECORDER = ROOT / "backend/tests/support/recorder"
PYTEST_PLUGIN = ("-p", "bwtidy_test_history")
SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, command TEXT, tier TEXT, started_at TEXT, stopped_at TEXT,
    duration_s REAL, result TEXT, exit_code INTEGER, commit_sha TEXT, branch TEXT,
    dirty INTEGER, host TEXT, cores INTEGER, mem_total_mb INTEGER, mem_available_mb INTEGER,
    settings TEXT
);
CREATE TABLE IF NOT EXISTS tests (
    id INTEGER PRIMARY KEY, run_id TEXT REFERENCES runs(id), suite TEXT, test_id TEXT,
    file TEXT, started_at TEXT, stopped_at TEXT, duration_s REAL, setup_s REAL, call_s REAL,
    teardown_s REAL, status TEXT, skip_reason TEXT, worker TEXT, stack INTEGER,
    attempt INTEGER, fail_info TEXT
);
CREATE TABLE IF NOT EXISTS unlocks (
    id INTEGER PRIMARY KEY, run_id TEXT REFERENCES runs(id), suite TEXT, stack INTEGER,
    started_at TEXT, stopped_at TEXT, duration_s REAL, status INTEGER
);
CREATE INDEX IF NOT EXISTS tests_by_test ON tests(test_id, suite);
CREATE INDEX IF NOT EXISTS tests_by_run ON tests(run_id);
CREATE INDEX IF NOT EXISTS runs_by_start ON runs(started_at);
CREATE INDEX IF NOT EXISTS unlocks_by_run ON unlocks(run_id);
PRAGMA user_version = 2;
COMMIT;
"""
INSERT = """
INSERT INTO tests (run_id, suite, test_id, file, started_at, stopped_at, duration_s,
                   setup_s, call_s, teardown_s, status, skip_reason, worker, stack,
                   attempt, fail_info)
VALUES (:run_id, :suite, :test_id, :file, :started_at, :stopped_at, :duration_s,
        :setup_s, :call_s, :teardown_s, :status, :skip_reason, :worker, :stack,
        :attempt, :fail_info)
"""
INSERT_UNLOCK = """
INSERT INTO unlocks (run_id, suite, stack, started_at, stopped_at, duration_s, status)
VALUES (:run_id, :suite, :stack, :started_at, :stopped_at, :duration_s, :status)
"""
## the line scripts/e2e writes into backend.log before it starts a stack's gateway
MARKER = re.compile(r"^=== .*?(?: ([+-]\d{4}))? scripts/e2e$")
SESSION = re.compile(
    r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) .*\bPOST /api/session for (\S+) "
    r"(starts|answered \d+)$"
)
UNLOCK_KEYS = {"suite", "stack", "started_at", "stopped_at", "duration_s", "status"}


def db_path(environ: Mapping[str, str]) -> Path:
    if path := environ.get(DATABASE):
        return Path(path).expanduser().resolve()
    data = environ.get("XDG_DATA_HOME") or "~/.local/share"
    return Path(data).expanduser().resolve() / "bwtidy/test-history.sqlite"


def enabled(environ: Mapping[str, str]) -> bool:
    return environ.get("BWTIDY_TEST_HISTORY") != "0" and environ.get("GITHUB_ACTIONS") != "true"


def warn(error: object) -> None:
    print("test-history:", " ".join(str(error).splitlines()), file=sys.stderr)


def connect(path: Path) -> sqlite3.Connection | None:
    db = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, timeout=30)
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 2:
            raise ValueError(f"database version {version} is newer than supported version 2")
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA foreign_keys = ON")
        if version < 2:
            db.executescript(SCHEMA)
        return db
    except (OSError, sqlite3.Error, ValueError) as error:
        if db is not None:
            db.close()
        warn(error)
        return None


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def memory(path: Path = Path("/proc/meminfo")) -> tuple[int | None, int | None]:
    values = {}
    try:
        for line in path.read_text().splitlines():
            key, _, rest = line.partition(":")
            if key in {"MemTotal", "MemAvailable"}:
                values[key] = int(rest.split()[0]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return values.get("MemTotal"), values.get("MemAvailable")


def rows(spool: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    tests = []
    unlocks = []
    for path in sorted(spool.glob("*.jsonl")):
        is_unlock = path.name.startswith("unlocks-")
        required = UNLOCK_KEYS if is_unlock else {"suite", "test_id", "status", "started_at"}
        records = unlocks if is_unlock else tests
        warned = False
        with path.open("rb") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict) or not required <= row.keys():
                        raise ValueError(
                            "incomplete unlock record" if is_unlock else "incomplete test record"
                        )
                    row["run_id"] = spool.name
                    records.append(row)
                except ValueError as error:
                    ## A killed writer can leave the last line unfinished.
                    if not warned:
                        warn(error)
                        warned = True
    tests.sort(key=lambda row: row["started_at"])
    attempts = Counter()
    for row in tests:
        key = row["suite"], row["test_id"]
        attempts[key] += 1
        row["attempt"] = attempts[key]
    return tests, unlocks


def parse_unlocks(log: str, suite: str, stack: int) -> list[dict[str, Any]]:
    """Pair each session POST with the next answer for that account in this run."""
    lines = log.splitlines()
    offset = ""
    for index in reversed(range(len(lines))):
        if marker := MARKER.match(lines[index]):
            offset = marker[1] or ""
            lines = lines[index + 1 :]
            break
    fmt = "%Y-%m-%d %H:%M:%S,%f" + ("%z" if offset else "")
    pending: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
    records = []
    for line in lines:
        if not (match := SESSION.match(line)):
            continue
        stamp, account, what = match.groups()
        instant = datetime.strptime(stamp + offset, fmt).astimezone(UTC)
        if what == "starts":
            record = {
                "suite": suite,
                "stack": stack,
                "started_at": instant.isoformat(timespec="milliseconds"),
                "stopped_at": None,
                "duration_s": None,
                "status": None,
            }
            records.append(record)
            pending.setdefault(account, []).append((instant, record))
        elif pending.get(account):
            started, record = pending[account].pop(0)
            record["stopped_at"] = instant.isoformat(timespec="milliseconds")
            record["duration_s"] = (instant - started).total_seconds()
            record["status"] = int(what.split()[1])
    return records


def ingest(
    db: sqlite3.Connection,
    spool: Path,
    result: str,
    exit_code: int | None = None,
    duration: float | None = None,
) -> None:
    stopped = now()
    tests, unlocks = rows(spool)
    with db:
        updated = db.execute(
            """UPDATE runs SET stopped_at=?, duration_s=?, result=?, exit_code=?
               WHERE id=? AND result IS NULL""",
            (stopped, duration, result, exit_code, spool.name),
        )
        if updated.rowcount:
            db.executemany(INSERT, tests)
            db.executemany(INSERT_UNLOCK, unlocks)
    shutil.rmtree(spool)


def recover(db: sqlite3.Connection) -> None:
    for spool in SPOOLS.iterdir():
        if (
            not spool.is_dir()
            or not db.execute("SELECT 1 FROM runs WHERE id=?", (spool.name,)).fetchone()
        ):
            continue
        try:
            with (spool / "lock").open("a") as lock:
                ## Another invocation in the same checkout may still be writing.
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                ingest(db, spool, "interrupted")
        except (BlockingIOError, FileNotFoundError):
            continue
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
            warn(error)


@dataclass
class Run:
    pid: int
    path: Path
    spool: Path
    lock: IO[str]
    start: float
    settings: dict[str, int | str]
    previous_db: str | None


_owner: Run | None = None


def start_run(
    command: list[str], tier: str | None, settings: Mapping[str, int | str | None]
) -> bool:
    """Return true only to the caller responsible for finishing this run."""
    global _owner
    if not enabled(os.environ) or os.environ.get(RUN):
        return False
    start, stamp = time.monotonic(), now()
    lock = None
    created = None
    try:
        path = db_path(os.environ)
        db = connect(path)
        if db is None:
            return False
        with closing(db):
            SPOOLS.mkdir(parents=True, exist_ok=True)
            recover(db)
            spool = SPOOLS / uuid.uuid4().hex
            chosen = {key: value for key, value in settings.items() if value is not None}
            metadata = (
                spool.name,
                json.dumps(command),
                tier,
                stamp,
                git.git("rev-parse", "HEAD").stdout.strip(),
                git.git("branch", "--show-current").stdout.strip() or None,
                int(bool(git.git("status", "--porcelain").stdout)),
                socket.gethostname(),
                os.cpu_count(),
                *memory(),
                json.dumps(chosen),
            )
            spool.mkdir()
            created = spool
            lock = (spool / "lock").open("w")
            fcntl.flock(lock, fcntl.LOCK_EX)
            with db:
                db.execute(
                    """INSERT INTO runs (id, command, tier, started_at, commit_sha, branch, dirty,
                       host, cores, mem_total_mb, mem_available_mb, settings)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    metadata,
                )
        _owner = Run(os.getpid(), path, spool, lock, start, chosen, os.environ.get(DATABASE))
        os.environ.update({RUN: spool.name, SPOOL: str(spool), DATABASE: str(path)})
        return True
    except Exception as error:
        if lock is not None:
            lock.close()
        if created is not None:
            shutil.rmtree(created, ignore_errors=True)
        warn(error)
        return False


def record_settings(**settings: int | str) -> None:
    """Add counts as the scheduler chooses them, after installing dependencies."""
    run = _owner
    if not run or run.pid != os.getpid():
        return
    run.settings.update(settings)
    try:
        db = connect(run.path)
        if db is not None:
            with closing(db), db:
                db.execute(
                    "UPDATE runs SET settings=? WHERE id=?",
                    (json.dumps(run.settings), run.spool.name),
                )
    except (OSError, sqlite3.Error) as error:
        warn(error)


def finish_run(exit_code: int, interrupted: bool) -> None:
    global _owner
    run = _owner
    if not run or run.pid != os.getpid():
        return
    _owner = None
    try:
        with run.lock:
            db = connect(run.path)
            if db is not None:
                result = "interrupted" if interrupted else "failed" if exit_code else "passed"
                with closing(db):
                    ingest(
                        db,
                        run.spool,
                        result,
                        exit_code,
                        time.monotonic() - run.start,
                    )
    except Exception as error:
        warn(error)
    finally:
        os.environ.pop(RUN, None)
        os.environ.pop(SPOOL, None)
        if run.previous_db is None:
            os.environ.pop(DATABASE, None)
        else:
            os.environ[DATABASE] = run.previous_db


def recorded(command: list[str], tier: str | None, action: Callable[[], int]) -> int:
    if not start_run(command, tier, {}):
        return action()
    code, interrupted = 1, False
    try:
        code = action()
        return code
    except KeyboardInterrupt:
        code, interrupted = 130, True
        raise
    finally:
        finish_run(code, interrupted)


def attach_recorder(argv: list[str], env: dict[str, str], suite: str) -> None:
    """Configure a fresh command and environment in place for one test process."""
    if not enabled(env) or not env.get(SPOOL):
        return
    env[SUITE] = suite
    if "pytest" in argv:
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(RECORDER), env.get("PYTHONPATH"))))
        argv.extend(PYTEST_PLUGIN)


def measured_integration_durations(environ: Mapping[str, str] | None = None) -> dict[str, float]:
    """Median seconds per integration file over its last 10 runs on this host.

    The key is the file name for the integration suite and ``FILE --root`` for
    integration-root, the way the scheduler names its jobs. It opens the
    database read-only and answers an empty mapping when recording is off, the
    database is missing or any error happens. A missing database is silent, any
    other error prints one warning on stderr.
    """
    env = os.environ if environ is None else environ
    if not enabled(env):
        return {}
    path = db_path(env)
    if not path.exists():
        return {}
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    except (OSError, sqlite3.Error) as error:
        warn(error)
        return {}
    try:
        with closing(db):
            host = socket.gethostname()
            rows = db.execute(
                """
                SELECT tests.suite, tests.file, tests.run_id, SUM(tests.duration_s) AS seconds,
                       MAX(runs.started_at) AS run_started
                FROM tests JOIN runs ON tests.run_id = runs.id
                WHERE runs.host = ? AND tests.suite IN ('integration', 'integration-root')
                  AND tests.duration_s IS NOT NULL
                GROUP BY tests.run_id, tests.suite, tests.file
                ORDER BY run_started DESC
                """,
                (host,),
            ).fetchall()
    except (OSError, sqlite3.Error) as error:
        warn(error)
        return {}

    per_file: dict[str, list[float]] = {}
    for suite, file, _run_id, seconds, _started in rows:
        if not file or seconds is None:
            continue
        name = Path(str(file)).name
        key = f"{name} --root" if suite == "integration-root" else name
        runs = per_file.setdefault(key, [])
        if len(runs) < 10:
            runs.append(float(seconds))
    return {key: statistics.median(values) for key, values in per_file.items() if values}
