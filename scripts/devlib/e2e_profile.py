"""The profile of an e2e run (scripts/e2e --profile): where the suite spends its time.

backend/tests/e2e/conftest.py appends one JSON line per test phase to phases-WORKER.jsonl in the
run's directory. summarize reads them with the POST /api/session lines of each stack's
backend.log and writes summary.json and summary.md beside them. Only node ids, numbers and
outcomes go into these files, never a report's text, which can hold vault values.
"""

import json
import os
import re
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any

from devlib import git

## the run's directory, set by scripts/e2e and read by tests/e2e/conftest.py
PROFILE_VAR = "BWTIDY_E2E_PROFILE"
PROFILE_DIR = Path(".cache") / "e2e-profile"
WHENS = ("setup", "call", "teardown")
SLOWEST = 30
## the line scripts/e2e writes into backend.log before it starts a stack's gateway
MARKER = re.compile(r"^=== .* scripts/e2e$")
SESSION = re.compile(
    r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) .*POST /api/session for (\S+) "
    r"(starts|answered \d+)$"
)


def run_dir(root: Path, now: datetime) -> Path:
    """ROOT/.cache/e2e-profile/STAMP, STAMP the local time as YYYYMMDD-HHMMSS."""
    return root / PROFILE_DIR / now.strftime("%Y%m%d-%H%M%S")


def memory(meminfo: Path = Path("/proc/meminfo")) -> dict[str, int | None]:
    """MemTotal and MemAvailable in kB, None for one that cannot be read."""
    values: dict[str, int | None] = {"MemTotal": None, "MemAvailable": None}
    try:
        lines = meminfo.read_text().splitlines()
    except OSError:
        return values
    for line in lines:
        key, _, rest = line.partition(":")
        if key in values and rest.split():
            values[key] = int(rest.split()[0])
    return values


def start_meta(stacks: list[int]) -> dict[str, Any]:
    """What summary.json says of the run, taken at its start."""
    result = git.git("rev-parse", "HEAD", check=False)
    return {
        "commit": result.stdout.strip() if result.returncode == 0 else None,
        "stacks": stacks,
        "cpus": os.cpu_count(),
        "memory_kb": memory(),
    }


def read_phases(directory: Path) -> list[dict[str, Any]]:
    """Every phase line of the run's phases-*.jsonl files."""
    phases = []
    for path in sorted(directory.glob("phases-*.jsonl")):
        for line in path.read_text().splitlines():
            if line.strip():
                phases.append(json.loads(line))
    return phases


def this_run(log: str) -> list[str]:
    """The lines of a backend.log after the last start marker of scripts/e2e."""
    lines = log.splitlines()
    starts = [index for index, line in enumerate(lines) if MARKER.match(line)]
    return lines[starts[-1] + 1 :] if starts else lines


def unlock_seconds(lines: list[str]) -> tuple[int, list[float]]:
    """The POST /api/session starts and the seconds of those answered, paired per account."""
    pending: dict[str, list[datetime]] = {}
    starts = 0
    seconds = []
    for line in lines:
        match = SESSION.match(line)
        if not match:
            continue
        stamp, account, what = match.groups()
        time = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S,%f")
        if what == "starts":
            starts += 1
            pending.setdefault(account, []).append(time)
        elif pending.get(account):
            seconds.append((time - pending[account].pop(0)).total_seconds())
    return starts, seconds


def unlocks(logs: dict[int, Path]) -> dict[str, dict[str, Any]]:
    """Per stack: the POST /api/session count and their total, median and max seconds."""
    result = {}
    for stack, path in logs.items():
        text = path.read_text(errors="replace") if path.exists() else ""
        starts, seconds = unlock_seconds(this_run(text))
        result[str(stack)] = {
            "count": starts,
            "answered": len(seconds),
            "total_s": round(sum(seconds), 3),
            "median_s": round(statistics.median(seconds), 3) if seconds else 0.0,
            "max_s": round(max(seconds), 3) if seconds else 0.0,
        }
    return result


def test_outcome(outcomes: dict[str, str]) -> str:
    """A test fails when one of its phases failed and skips when its setup or call skipped."""
    if "failed" in outcomes.values():
        return "failed"
    if "skipped" in (outcomes.get("setup"), outcomes.get("call")):
        return "skipped"
    return "passed"


def files(phases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per test file its counts and seconds of each phase, the largest total first."""
    tests: dict[str, dict[str, str]] = {}
    sums: dict[str, dict[str, float]] = {}
    for phase in phases:
        nodeid = phase["nodeid"]
        path = nodeid.split("::")[0]
        tests.setdefault(nodeid, {})[phase["when"]] = phase["outcome"]
        file_sums = sums.setdefault(path, dict.fromkeys(WHENS, 0.0))
        file_sums[phase["when"]] = file_sums.get(phase["when"], 0.0) + phase["duration"]
    counts: dict[str, dict[str, int]] = {
        path: dict.fromkeys(("tests", "passed", "failed", "skipped"), 0) for path in sums
    }
    for nodeid, outcomes in tests.items():
        count = counts[nodeid.split("::")[0]]
        count["tests"] += 1
        count[test_outcome(outcomes)] += 1
    rows: list[dict[str, Any]] = []
    for path, count in counts.items():
        row: dict[str, Any] = {"file": path, **count}
        for when in WHENS:
            row[f"{when}_s"] = round(sums[path][when], 3)
        row["total_s"] = round(sum(sums[path][when] for when in WHENS), 3)
        rows.append(row)
    return sorted(rows, key=lambda row: (-row["total_s"], row["file"]))


def slowest(phases: list[dict[str, Any]], count: int = SLOWEST) -> list[dict[str, Any]]:
    ordered = sorted(phases, key=lambda phase: -phase["duration"])[:count]
    return [
        {"nodeid": p["nodeid"], "when": p["when"], "seconds": round(p["duration"], 3)}
        for p in ordered
    ]


def shares(phases: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """The seconds of setup, call and teardown and their share of the total stack time."""
    sums = dict.fromkeys(WHENS, 0.0)
    for phase in phases:
        sums[phase["when"]] = sums.get(phase["when"], 0.0) + phase["duration"]
    total = sum(sums.values())
    return {
        when: {
            "seconds": round(sums[when], 3),
            "share": round(sums[when] / total, 4) if total else 0.0,
        }
        for when in WHENS
    }


def summary(
    phases: list[dict[str, Any]], logs: dict[int, Path], meta: dict[str, Any]
) -> dict[str, Any]:
    rows = files(phases)
    return {
        "meta": meta,
        "tests": sum(row["tests"] for row in rows),
        "stack_seconds": round(sum(phase["duration"] for phase in phases), 3),
        "files": rows,
        "slowest": slowest(phases),
        "shares": shares(phases),
        "unlocks": unlocks(logs),
    }


def markdown(data: dict[str, Any]) -> str:
    meta = data["meta"]
    memory_kb = meta.get("memory_kb", {})
    lines = [
        "# E2e profile",
        "",
        f"- Commit: {meta.get('commit')}",
        f"- Stacks: {', '.join(str(stack) for stack in meta.get('stacks', []))}",
        f"- CPUs: {meta.get('cpus')}",
        f"- MemTotal: {memory_kb.get('MemTotal')} kB, MemAvailable: "
        f"{memory_kb.get('MemAvailable')} kB at the start",
        f"- Wall time: {meta.get('wall_s')} s",
        f"- Pytest exit code: {meta.get('exit_code')}",
        f"- Tests: {data['tests']}, stack time {data['stack_seconds']} s",
        "",
        "## Files",
        "",
        "| File | Tests | Passed | Failed | Skipped | Setup s | Call s | Teardown s | Total s |",
        "| ---- | ----: | -----: | -----: | ------: | ------: | -----: | ---------: | ------: |",
    ]
    for row in data["files"]:
        lines.append(
            f"| {row['file']} | {row['tests']} | {row['passed']} | {row['failed']} "
            f"| {row['skipped']} | {row['setup_s']} | {row['call_s']} | {row['teardown_s']} "
            f"| {row['total_s']} |"
        )
    lines += ["", "## Phases", "", "| Phase | Seconds | Share |", "| ----- | ------: | ----: |"]
    for when, share in data["shares"].items():
        lines.append(f"| {when} | {share['seconds']} | {share['share'] * 100:.1f} % |")
    lines += [
        "",
        "## Unlocks (POST /api/session)",
        "",
        "| Stack | Count | Total s | Median s | Max s |",
        "| ----: | ----: | ------: | -------: | ----: |",
    ]
    for stack, unlock in data["unlocks"].items():
        lines.append(
            f"| {stack} | {unlock['count']} | {unlock['total_s']} | {unlock['median_s']} "
            f"| {unlock['max_s']} |"
        )
    lines += [
        "",
        f"## The {SLOWEST} slowest phases",
        "",
        "| Test | Phase | Seconds |",
        "| ---- | ----- | ------: |",
    ]
    for phase in data["slowest"]:
        lines.append(f"| {phase['nodeid']} | {phase['when']} | {phase['seconds']} |")
    return "\n".join(lines) + "\n"


def write_summary(directory: Path, logs: dict[int, Path], meta: dict[str, Any]) -> dict[str, Any]:
    """Write summary.json and summary.md of the run into its directory and return the data."""
    directory.mkdir(parents=True, exist_ok=True)
    data = summary(read_phases(directory), logs, meta)
    (directory / "summary.json").write_text(json.dumps(data, indent=2) + "\n")
    (directory / "summary.md").write_text(markdown(data))
    return data
