"""Write completed tests to the local history spool, once per test even under xdist."""

import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

LIMIT = 64 * 1024


def capped(text: str) -> str:
    data = text.encode("utf-8", errors="replace")
    if len(data) <= LIMIT:
        return text
    size = (LIMIT - 32) // 2
    first = data[:size].decode(errors="ignore")
    last = data[-size:].decode(errors="ignore")
    cut = len(data) - len(first.encode()) - len(last.encode())
    return f"{first}\n... {cut} bytes cut ...\n{last}"


def stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="milliseconds")


def outcome(reports: list[pytest.TestReport]) -> tuple[str, str | None]:
    if any(r.failed and r.when != "call" for r in reports):
        return "error", None
    for report in reports:
        if hasattr(report, "wasxfail"):
            return ("xfailed" if report.skipped else "xpassed"), None
        if report.failed:
            return "failed", None
        if report.skipped:
            reason = report.longrepr
            if isinstance(reason, tuple):
                return "skipped", reason[2].removeprefix("Skipped: ")
            return "skipped", report.longreprtext
    return "passed", None


def failure(reports: list[pytest.TestReport]) -> str:
    parts = [report.longreprtext for report in reports if report.failed]
    ## Later reports repeat captures from earlier phases.
    sections = dict(section for report in reports for section in report.sections)
    parts.extend(f"{title}\n{body}" for title, body in sections.items())
    return capped("\n".join(parts))


class Recorder:
    def __init__(self, spool: Path) -> None:
        self.suite = os.environ.get("BWTIDY_TEST_HISTORY_SUITE", "backend")
        self.path = spool / f"pytest-{self.suite}-{os.getpid()}.jsonl"
        self.worker = os.environ.get("PYTEST_XDIST_WORKER")
        self.pending: dict[str, list[pytest.TestReport]] = {}
        self.starts: dict[str, float] = {}
        self.disabled = False

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item: pytest.Item) -> None:
        self.starts[item.nodeid] = time.time()
        self.pending[item.nodeid] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        ## The xdist controller sees each worker's reports again.
        if getattr(report, "node", None) is not None:
            return
        self.pending.setdefault(report.nodeid, []).append(report)
        if report.when == "teardown":
            self.finish(report.nodeid, interrupted=False)

    def pytest_sessionfinish(self) -> None:
        for nodeid in list(self.pending):
            self.finish(nodeid, interrupted=True)

    def finish(self, nodeid: str, interrupted: bool) -> None:
        reports = self.pending.pop(nodeid)
        start = self.starts.pop(nodeid, None)
        if self.disabled:
            return
        try:
            status, reason = ("interrupted", None) if interrupted else outcome(reports)
            seconds = dict.fromkeys(("setup", "call", "teardown"), 0.0)
            for report in reports:
                if report.when is not None:
                    seconds[report.when] += report.duration
            stack = os.environ.get("BWTIDY_STACK")
            row = {
                "suite": self.suite,
                "test_id": nodeid,
                "file": nodeid.split("::", 1)[0],
                "started_at": stamp(reports[0].start if reports else start or time.time()),
                "stopped_at": stamp(time.time() if interrupted else reports[-1].stop),
                "duration_s": sum(seconds.values()),
                "setup_s": seconds["setup"],
                "call_s": seconds["call"],
                "teardown_s": seconds["teardown"],
                "status": status,
                "skip_reason": reason,
                "worker": self.worker,
                "stack": int(stack) if stack else None,
                "fail_info": failure(reports) if status in {"failed", "error"} else None,
            }
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(row) + "\n")
        except Exception as error:
            self.disabled = True
            print("test-history:", " ".join(str(error).splitlines()), file=sys.stderr)


def pytest_configure(config: pytest.Config) -> None:
    if spool := os.environ.get("BWTIDY_TEST_HISTORY_SPOOL"):
        ## The gateway passes PYTHONPATH to its workers. Only pytest needs our directory.
        first, separator, previous = os.environ.get("PYTHONPATH", "").partition(os.pathsep)
        if first == str(Path(__file__).parent):
            if separator:
                os.environ["PYTHONPATH"] = previous
            else:
                os.environ.pop("PYTHONPATH")
        config.pluginmanager.register(Recorder(Path(spool)))
