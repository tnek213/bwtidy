"""The demo's usage stats (dev/demo.md, Usage stats): what the wrapper adds to bwtidy's stats,
GET /demo/stats.json, the Usage section of the start page and the vendored uPlot.

The wrapper runs as in test_gateway.py, with the fake worker and a mock controller, and with
BWTIDY_STATS on in a file of the test's own.
"""

import contextlib
import hashlib
import html
import json
import re
import sqlite3
from collections.abc import Generator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from bwtidy.stats import db

from bwtidy_demo import gateway, stats
from bwtidy_demo.gateway import NOTES, create_demo_app
from tests.test_gateway import (
    Env,
    FakeController,
    demo_settings,
    email,
    gateway_settings,
    quick,
    tmp_path,
    wait_for,
)

## the fixtures of test_gateway.py, used here by their names
__all__ = ["quick", "tmp_path"]

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "demo" / "src" / "bwtidy_demo" / "static"
VAULT_ID = "amber-paper-cloud-river"
MIDNIGHT = datetime(2026, 11, 28, tzinfo=UTC)
STATUS = {"ready": 1, "taken": 1, "building": 1, "failed": 0, "max": 6}


class StatusController(FakeController):
    """The fake controller with GET /status."""

    def __init__(self, ready: list[str] | None = None, full: bool = False) -> None:
        super().__init__(ready, full)
        self.status_calls = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/status":
            self.status_calls += 1
            return httpx.Response(200, json=STATUS)
        return super().handle(request)


@contextlib.contextmanager
def stats_env(
    tmp_path: Path, controller: FakeController | None = None, on: bool = True, **demo: Any
) -> Generator[Env]:
    from fastapi.testclient import TestClient

    controller = controller or StatusController()
    extra = {"stats": True, "stats_db": tmp_path / "stats.db"} if on else {}
    app = create_demo_app(
        gateway_settings(tmp_path, **extra),
        demo_settings(**demo),
        transport=httpx.MockTransport(controller.handle),
    )
    with TestClient(app) as client:
        yield Env(client, controller, tmp_path)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    with stats_env(tmp_path) as opened:
        yield opened


def rows(env: Env, query: str) -> list[tuple]:
    conn = sqlite3.connect(env.root / "stats.db")
    try:
        return conn.execute(query).fetchall()
    finally:
        conn.close()


def flush(env: Env) -> None:
    """A capacity sample now, and everything seen written."""
    recorder = env.gateway.recorder
    env.call(recorder.sample)
    env.call(recorder.flush)


def samples(env: Env) -> list[dict[str, Any]]:
    return [json.loads(extra) for (extra,) in rows(env, "SELECT extra FROM capacity ORDER BY at")]


## --- what the wrapper records


def test_only_gets_that_render_the_start_page_count_as_views(env: Env):
    now = MIDNIGHT
    env.gateway.recorder._now = lambda: now
    headers = {"User-Agent": "visitor-agent", "X-Forwarded-For": "192.0.2.1"}
    assert env.request("GET", "/demo", headers=headers).status_code == 200
    env.call(env.gateway.recorder.flush)
    assert env.request("GET", "/demo?note=full", headers=headers).status_code == 200
    env.request("HEAD", "/demo", headers=headers)
    assert env.request("GET", "/api/health", headers=headers).status_code == 200
    env.call(env.gateway.recorder.flush)

    assert [row[1] for row in rows(env, "PRAGMA table_info(demo_views)")] == ["day", "count"]
    assert rows(env, "SELECT * FROM demo_views") == [("2026-11-28", 2)]
    assert rows(env, "SELECT * FROM events") == []
    assert rows(env, "SELECT * FROM daily") == []
    now += timedelta(days=1)
    assert env.request("GET", "/demo", headers=headers).status_code == 200
    env.call(env.gateway.recorder.flush)
    assert rows(env, "SELECT * FROM demo_views ORDER BY day") == [
        ("2026-11-28", 2),
        ("2026-11-29", 1),
    ]


def test_weekly_traffic_starts_with_data_and_fills_empty_weeks(env: Env):
    now = datetime(2027, 1, 16, tzinfo=UTC)
    env.demo.usage._now = lambda: now
    conn = db.open_stats(env.root / "stats.db")
    try:
        db.write(
            conn,
            [],
            [],
            [
                db.Sample("2026-12-20T23:59:59Z", 0, 6, 0, '{"sessions": 0}'),
                db.Sample("2026-12-27T23:59:59Z", 1, 6, 0, '{"sessions": 2}'),
                db.Sample("2027-01-04T00:00:00Z", 1, 6, 0, '{"sessions": 3}'),
                db.Sample("2027-01-16T00:00:00Z", 1, 6, 0, '{"sessions": 1}'),
            ],
            [("2027-01-04", 5), ("2027-01-05", 2), ("2027-01-16", 4)],
        )
    finally:
        conn.close()
    usage = env.request("GET", "/demo/stats.json").json()["demo"]
    assert usage["traffic"] == {
        "views": 11,
        "starts": 6,
        "views_today": 4,
        "weeks": [
            {"week": "2026-12-21", "views": 0, "starts": 2},
            {"week": "2026-12-28", "views": 0, "starts": 0},
            {"week": "2027-01-04", "views": 7, "starts": 3},
            {"week": "2027-01-11", "views": 4, "starts": 1},
        ],
    }
    assert usage["today"]["vaults_started"] == 1
    page = section(env.request("GET", "/demo").text)
    assert cells(page, stats.WEEKLY_TITLE) == [
        ["2026-12-21", "0", "2"],
        ["2026-12-28", "0", "0"],
        ["2027-01-04", "7", "3"],
        ["2027-01-11", "4", "1"],
    ]


def test_events_carry_the_vault_id_and_samples_the_demos_numbers(env: Env):
    wait_for(lambda: env.demo.counters.status is not None, "the controller's counts")
    cookies = env.start()
    assert env.request("GET", "/api/grid", cookies).status_code == 200
    flush(env)
    accounts = {account for (account,) in rows(env, "SELECT account FROM events")}
    assert accounts == {VAULT_ID}
    [extra] = samples(env)
    assert extra["sessions"] == 1
    assert extra["got_in_after_waiting"] == 0
    assert extra["turned_away_no_vault"] == extra["turned_away_full"] == 0
    assert extra["wait_ms_total"] == extra["wait_ms_max"] > 0
    assert {name: extra[name] for name in ("ready", "building", "max")} == {
        "ready": 1,
        "building": 1,
        "max": 6,
    }
    assert (extra["ended_active"], extra["ended_unloaded"]) == ([], 0)
    ## the counts start over with each sample
    flush(env)
    assert samples(env)[-1]["sessions"] == 0


def test_a_visitor_turned_away_without_a_ready_vault_counts_in_the_sample(tmp_path: Path):
    with stats_env(tmp_path, StatusController(ready=[])) as env:
        answer = env.request("POST", "/demo/start", data={"start_id": "s" * 32})
        assert answer.headers["location"] == "/demo?note=free"
        retry = env.request("POST", "/demo/start", data={"start_id": "r" * 32, "retry": "1"})
        assert retry.headers["location"] == "/demo?note=free"
        flush(env)
        [extra] = samples(env)
    assert extra["turned_away_no_vault"] == 1
    assert extra["turned_away_full"] == 0
    assert extra["sessions"] == 0


def test_a_visitor_turned_away_with_every_vault_handed_out_counts_as_full(tmp_path: Path):
    with stats_env(tmp_path, StatusController(ready=[], full=True)) as env:
        answer = env.request("POST", "/demo/start", data={"start_id": "s" * 32})
        assert answer.headers["location"] == "/demo?note=full"
        retry = env.request("POST", "/demo/start", data={"start_id": "r" * 32, "retry": "1"})
        assert retry.headers["location"] == "/demo?note=full"
        flush(env)
        [extra] = samples(env)
    assert extra["turned_away_no_vault"] == 0
    assert extra["turned_away_full"] == 1


def test_a_retry_that_gets_a_vault_counts_once_in_the_next_sample(env: Env):
    start_id = "r" * 32
    retry = env.request("POST", "/demo/start", data={"start_id": start_id, "retry": "1"})
    assert retry.headers["location"] == "/"
    joined = env.request("POST", "/demo/start", data={"start_id": start_id})
    assert joined.cookies == retry.cookies
    flush(env)
    [extra] = samples(env)
    assert extra["sessions"] == extra["got_in_after_waiting"] == 1
    assert extra["turned_away_no_vault"] == extra["turned_away_full"] == 0
    flush(env)
    assert samples(env)[-1]["got_in_after_waiting"] == 0


KEY = "operator-key-0123456789abcdef"
UNCOUNTED = {gateway.UNCOUNTED_COOKIE: KEY}


def uncounted_demo(env: Env, cookies: dict[str, str]) -> None:
    """A whole demo of a browser with these cookies: the start page, a start, a request, its
    activity and its end."""
    assert env.request("GET", "/demo", cookies).status_code == 200
    started = env.request("POST", "/demo/start", cookies)
    assert started.headers["location"] == "/"
    demo = {**cookies, **dict(started.cookies)}
    assert env.request("GET", "/api/grid", demo).status_code == 200
    assert env.request("POST", "/demo/activity?kind=load", demo).status_code == 204
    env.request("POST", "/demo/end", demo)


def test_an_uncounted_browser_leaves_nothing_in_the_stats(tmp_path: Path):
    with stats_env(tmp_path, uncounted_key=KEY) as env:
        uncounted_demo(env, UNCOUNTED)
        assert env.controller.taken == [email("amber")]
        assert env.demo.uncounted == set()
        flush(env)
        [extra] = samples(env)
        assert rows(env, "SELECT * FROM demo_views") == []
        assert rows(env, "SELECT * FROM events") == []
        assert rows(env, "SELECT * FROM errors") == []
    assert extra["sessions"] == 0
    assert (extra["wait_ms_total"], extra["wait_ms_max"]) == (0, 0)
    assert (extra["ended_active"], extra["ended_unloaded"]) == ([], 0)


@pytest.mark.parametrize("cookies", [{}, {gateway.UNCOUNTED_COOKIE: KEY + "x"}])
def test_without_the_right_cookie_everything_counts(tmp_path: Path, cookies: dict[str, str]):
    with stats_env(tmp_path, uncounted_key=KEY) as env:
        uncounted_demo(env, cookies)
        flush(env)
        [extra] = samples(env)
        assert rows(env, "SELECT sum(count) FROM demo_views") == [(1,)]
        assert {account for (account,) in rows(env, "SELECT account FROM events")} == {VAULT_ID}
        assert rows(env, "SELECT channel, status FROM events") == [("ui", 200)]
    assert extra["sessions"] == 1
    assert (extra["ended_active"], extra["ended_unloaded"]) == ([0], 0)


def test_an_uncounted_browser_counts_as_any_other_with_the_key_off(tmp_path: Path):
    with stats_env(tmp_path) as env:
        uncounted_demo(env, UNCOUNTED)
        flush(env)
        [extra] = samples(env)
        assert rows(env, "SELECT sum(count) FROM demo_views") == [(1,)]
        assert {account for (account,) in rows(env, "SELECT account FROM events")} == {VAULT_ID}
    assert extra["sessions"] == 1


@pytest.mark.parametrize("full", [False, True])
def test_an_uncounted_start_turned_away_counts_no_refusal(tmp_path: Path, full: bool):
    controller = StatusController(ready=[], full=full)
    with stats_env(tmp_path, controller, uncounted_key=KEY) as env:
        answer = env.request("POST", "/demo/start", UNCOUNTED, data={"start_id": "s" * 32})
        assert answer.headers["location"] == f"/demo?note={'full' if full else 'free'}"
        answer = env.request("POST", "/demo/start", UNCOUNTED)
        assert answer.headers["location"] == f"/demo?note={'full' if full else 'free'}"
        flush(env)
        [extra] = samples(env)
    assert (extra["turned_away_no_vault"], extra["turned_away_full"]) == (0, 0)


def test_an_uncounted_retry_counts_nothing_even_when_it_gets_a_vault(tmp_path: Path):
    controller = StatusController(ready=[], full=True)
    with stats_env(tmp_path, controller, uncounted_key=KEY) as env:
        refused = env.request("POST", "/demo/start", UNCOUNTED, data={"retry": "1"})
        assert refused.headers["location"] == "/demo?note=full"
        controller.ready.append(email("amber"))
        form = {"start_id": "r" * 32, "retry": "1"}
        retry = env.request("POST", "/demo/start", UNCOUNTED, data=form)
        assert retry.headers["location"] == "/"
        flush(env)
        [extra] = samples(env)
    assert extra["sessions"] == extra["got_in_after_waiting"] == 0
    assert extra["turned_away_no_vault"] == extra["turned_away_full"] == 0


def test_the_counters_keep_the_two_reasons_apart():
    counters = stats.Counters()
    counters.refused(full=False)
    counters.refused(full=True)
    counters.refused(full=True)
    found = counters.extra()
    assert (found["turned_away_no_vault"], found["turned_away_full"]) == (1, 2)
    again = counters.extra()
    assert (again["turned_away_no_vault"], again["turned_away_full"]) == (0, 0)


def test_the_counters_hand_each_ended_demo_to_one_sample():
    counters = stats.Counters()
    counters.ended(stats.Activity(loaded=True, active=60))
    counters.ended(stats.Activity())
    counters.ended(stats.Activity(loaded=True))
    found = counters.extra()
    assert (found["ended_active"], found["ended_unloaded"]) == ([60, 0], 1)
    again = counters.extra()
    assert (again["ended_active"], again["ended_unloaded"]) == ([], 0)


def test_an_active_report_counts_once_per_25_seconds():
    activity = stats.Activity()
    activity.report("active", 100.0)
    activity.report("active", 124.9)
    activity.report("other", 200.0)
    assert (activity.loaded, activity.active) == (False, 30)
    activity.report("active", 125.0)
    activity.report("load", 126.0)
    assert (activity.loaded, activity.active) == (True, 60)


def test_a_controller_that_does_not_answer_leaves_its_counts_out(tmp_path: Path):
    controller = FakeController()
    with stats_env(tmp_path, controller) as env:
        flush(env)
        [extra] = samples(env)
    assert "ready" not in extra
    assert "max" not in extra
    assert extra["sessions"] == 0


def test_stats_off_records_nothing_and_shows_nothing(tmp_path: Path):
    controller = StatusController()
    with stats_env(tmp_path, controller, on=False) as env:
        env.start()
        page = env.request("GET", "/demo")
        assert page.status_code == 200
        assert "Usage" not in page.text
        assert "uPlot" not in page.text
        assert env.request("GET", "/demo/stats.json").status_code == 404
    assert controller.status_calls == 0
    assert not (tmp_path / "stats.db").exists()


## --- stats.json


def test_stats_json_holds_no_vault_id_or_password(env: Env):
    env.gateway.recorder._now = env.demo.usage._now = lambda: MIDNIGHT
    cookies = env.start()
    env.request("GET", "/api/grid", cookies)
    flush(env)
    answer = env.request("GET", "/demo/stats.json")
    assert answer.status_code == 200
    usage = answer.json()
    assert usage["demo"]["vaults_started"] == 1
    assert usage["demo"]["today"]["vaults_started"] == 1
    assert usage["totals"]["ui_operations"] == 1
    for value in (VAULT_ID, "amber", email("amber"), "password-of-", "@"):
        assert value not in answer.text


def test_the_active_time_shows_no_vault_id(env: Env):
    env.gateway.recorder._now = env.demo.usage._now = lambda: MIDNIGHT
    cookies = env.start()
    assert env.request("POST", "/demo/activity?kind=load", cookies).status_code == 204
    assert env.request("POST", "/demo/activity?kind=active", cookies).status_code == 204
    env.request("POST", "/demo/end", cookies)
    flush(env)
    answer = env.request("GET", "/demo/stats.json")
    assert answer.json()["demo"]["active_time"] == {
        "demos": 1,
        "min": 30,
        "median": 30,
        "average": 30,
        "max": 30,
        "never_loaded": 0,
    }
    page = env.request("GET", "/demo").text
    for part in VAULT_ID.split("-"):
        assert part not in answer.text
        assert part not in page


def test_stats_json_and_the_page_read_the_database_once_a_minute(
    env: Env, monkeypatch: pytest.MonkeyPatch
):
    reads: list[datetime] = []
    real = stats.read_usage

    def counted(path: Path, now: datetime, demos: int) -> dict[str, Any]:
        reads.append(now)
        return real(path, now, demos)

    monkeypatch.setattr(stats, "read_usage", counted)
    clock = [1000.0]
    env.demo.usage._clock = lambda: clock[0]
    for path in ("/demo/stats.json", "/demo", "/demo/stats.json", "/demo"):
        assert env.request("GET", path).status_code == 200
    assert len(reads) == 1
    clock[0] += stats.CACHE_SECONDS - 1
    env.request("GET", "/demo/stats.json")
    assert len(reads) == 1
    clock[0] += 2
    env.request("GET", "/demo/stats.json")
    env.request("GET", "/demo")
    assert len(reads) == 2


def test_a_stats_failure_fails_no_visitor(env: Env, monkeypatch: pytest.MonkeyPatch, caplog):
    def broken(path: Path, now: datetime, demos: int) -> dict[str, Any]:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(stats, "read_usage", broken)
    page = env.request("GET", "/demo")
    assert page.status_code == 200
    assert stats.UNAVAILABLE in page.text
    assert "Start demo" in page.text
    assert env.request("GET", "/demo/stats.json").status_code == 503
    env.start()
    assert "Reading the usage stats failed: OperationalError disk I/O error" in caplog.text


## --- the start page


## a day of the chart without a visitor turned away
DAY = {"turned_away_no_vault": 0, "turned_away_full": 0}


def seed(env: Env, now: datetime) -> None:
    """A few fake sessions: two UI operations, one failed, three MCP calls, an error, and
    samples on three UTC days, two of them on the day before now and one with a visitor
    turned away."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    at = db.stamp(max(now - timedelta(minutes=5), midnight))
    events = [
        db.Event(at, "a", "ui", "GET /api/grid", True, 200, 30, "test"),
        db.Event(at, "a", "ui", "POST /api/mcp", False, 500, 40, "test"),
        db.Event(at, "b", "mcp", "list_items", True, 200, 20, "test"),
        db.Event(at, "b", "mcp", "list_items", True, 200, 20, "test"),
        db.Event(at, "b", "mcp", "tools/list", True, 200, 5, "test"),
    ]
    errors = [
        db.ErrorSeen(
            at,
            "f" * 64,
            "KeyError",
            json.dumps([["items/edit.py", "apply", 12]]),
            "ui",
            "POST /api/mcp",
            "test",
        )
    ]
    times = [
        now - timedelta(days=days, minutes=minutes)
        for days, minutes in ((2, 1), (1, 2), (1, 1), (0, 1))
    ]
    extras = [
        {
            "sessions": 1,
            "turned_away_no_vault": 0,
            "turned_away_full": 0,
            "wait_ms_total": 12000,
            "wait_ms_max": 12000,
            "max": 6,
        },
        {
            "sessions": 2,
            "turned_away_no_vault": 2,
            "turned_away_full": 1,
            "wait_ms_total": 30000,
            "wait_ms_max": 18000,
            "max": 6,
        },
        {
            "sessions": 0,
            "turned_away_no_vault": 0,
            "turned_away_full": 0,
            "wait_ms_total": 0,
            "wait_ms_max": 0,
            "max": 6,
        },
        {
            "sessions": 1,
            "turned_away_no_vault": 0,
            "turned_away_full": 0,
            "wait_ms_total": 14000,
            "wait_ms_max": 14000,
            "max": 6,
        },
    ]
    sampled = [
        db.Sample(db.stamp(when), active, 6, 0, json.dumps(extra))
        for when, active, extra in zip(times, (1, 6, 2, 3), extras, strict=True)
    ]
    conn = db.open_stats(env.root / "stats.db")
    try:
        db.write(conn, events, errors, sampled)
    finally:
        conn.close()


def section(page: str) -> str:
    start = page.index('<section class="card usage"')
    return page[start : page.index("</section>", start)]


def cells(html: str, caption: str) -> list[list[str]]:
    """The body rows of the table with this caption, each cell's text without tags."""
    start = html.index(f'<caption class="sr-only">{caption}</caption>')
    body = html[html.index("<tbody>", start) : html.index("</tbody>", start)]
    return [
        [re.sub(r"<[^>]+>", "", cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row)]
        for row in re.findall(r"<tr>(.*?)</tr>", body)
    ]


def facts(html: str) -> list[tuple[str, str]]:
    """The rows of every facts-list in this HTML, in order."""
    return re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", html)


def server(usage: str) -> str:
    """The collapsed section about the demo server, closed by default."""
    start = usage.index('<details class="demo-server">')
    return usage[start : usage.index("</details>", start)]


def heads(html: str, caption: str) -> list[str]:
    """The header cells of the table with this caption, each cell's text without tags."""
    start = html.index(f'<caption class="sr-only">{caption}</caption>')
    head = html[html.index("<thead>", start) : html.index("</thead>", start)]
    return [re.sub(r"<[^>]+>", "", cell) for cell in re.findall(r"<th\b[^>]*>(.*?)</th>", head)]


@pytest.mark.parametrize(
    "now",
    [
        pytest.param(MIDNIGHT + timedelta(hours=12), id="midday"),
        pytest.param(MIDNIGHT + timedelta(minutes=2), id="just-after-midnight"),
    ],
)
def test_the_start_page_renders_the_numbers_and_tables_without_javascript(env: Env, now: datetime):
    env.demo.usage._now = lambda: now
    seed(env, now)
    page = env.request("GET", "/demo").text
    usage = section(page)
    ## everything but the chart is in the HTML: strip the scripts and the numbers stay
    without_scripts = re.sub(r"<script\b.*?</script>", "", page, flags=re.DOTALL)
    assert section(without_scripts) == usage
    assert stats.LINE in usage
    tiles = re.findall(
        r'<span class="value">(.*?)</span><span class="label">(.*?)</span>'
        r'<span class="today">(.*?)</span>',
        usage,
    )
    values = {label: (value, today) for value, label, today in tiles}
    assert values["UI operations"] == ("2", "2 today")
    assert values["MCP calls"] == ("3", "3 today")
    seen = db.stamp(max(now - timedelta(minutes=5), now.replace(hour=0, minute=0)))
    assert values["unexpected error in 7 days"] == ("1", f"last at {seen[11:16]} UTC")
    assert "succeeded" not in values
    ## the samples of the days before count in the totals only
    assert values["demo vaults used"] == ("4", "1 today")
    assert values["Demos started"] == ("4", "All time · 1 today")
    assert values["Start page views"] == ("0", "All time · 0 today")
    extra = '<details id="usage-extra">\n    <summary>Extra</summary>'
    assert usage.index(extra) > usage.index("Errors by operation")
    assert cells(usage, stats.WEEKLY_TITLE) == [["2026-11-23", "0", "4"]]
    assert "Totals for the last 200 days. Today starts at midnight UTC." in usage
    assert facts(usage) == [
        ("Time in use", "no demo has ended yet"),
        ("Had to wait", "3 (0 got in, 1 because the demo was full)"),
        ("Left during start", "0"),
        ("Start time", "14 s on average, 18 s at most"),
        ("Instant starts", "0 of 4 (a demo was kept ready)"),
    ]
    for old in ("Turned away because", "Starting a demo took", "time actively used"):
        assert old not in usage
    assert heads(usage, "Operations by channel") == [
        "Channel",
        "Operation",
        "Succeeded",
        "Refused",
        "Failed",
    ]
    ## the crash of POST /api/mcp is Failed, not Refused, and has no note
    assert cells(usage, "Operations by channel") == [
        ["MCP", "list_items", "2", "0", "0"],
        ["MCP", "tools/list", "1", "0", "0"],
        ["Web UI", "Load the vault grid", "1", "0", "0"],
        ["Web UI", "Turn MCP on or off", "0", "0", "1"],
    ]
    assert stats.OPERATIONS_NOTE in usage
    assert "ops-note-" not in usage
    assert cells(usage, "Errors by operation") == [
        ["Web UI", "Turn MCP on or off", "KeyError", "1"]
    ]
    assert usage.count('<span title="POST /api/mcp">Turn MCP on or off</span>') == 2
    ## no frame, no fingerprint, no account
    assert "items/edit.py" not in page
    assert "f" * 64 not in page
    ## the larger of the two samples on 2026-11-27 is its most at once
    assert cells(usage, "Sessions per day") == [
        ["2026-11-26", "1", "6", "0", "0"],
        ["2026-11-27", "6", "6", "2", "1"],
        ["2026-11-28", "3", "6", "0", "0"],
    ]
    assert heads(usage, "Sessions per day") == [
        "Day (UTC)",
        "Most at once",
        "Capacity",
        "No vault ready",
        "Full",
    ]
    assert "<h3>Most sessions at once per day, last 14 days</h3>" in usage
    demo = env.request("GET", "/demo/stats.json").json()["demo"]
    assert "hours" not in demo
    assert demo["days"] == [
        {**DAY, "day": "2026-11-26", "active": 1, "capacity": 6},
        {
            **DAY,
            "day": "2026-11-27",
            "active": 6,
            "capacity": 6,
            "turned_away_no_vault": 2,
            "turned_away_full": 1,
        },
        {**DAY, "day": "2026-11-28", "active": 3, "capacity": 6},
    ]
    ## the chart's table is collapsed, the chart itself waits for the script
    assert "<details>" in usage
    assert '<div id="usage-chart"' in usage and " hidden>" in usage
    assert '<link rel="stylesheet" href="/demo/static/uplot/uPlot.min.css" />' in page
    assert '<script src="/demo/static/uplot/uPlot.iife.min.js" defer></script>' in page


def test_got_in_after_waiting_sums_the_window_and_today_from_midnight_utc(env: Env):
    env.demo.usage._now = lambda: MIDNIGHT + timedelta(hours=12)
    conn = db.open_stats(env.root / "stats.db")
    try:
        db.write(
            conn,
            [],
            [],
            [
                db.Sample("2026-01-01T00:00:00Z", 1, 6, 0, '{"got_in_after_waiting": 8}'),
                db.Sample("2026-11-27T23:59:59Z", 1, 6, 0, '{"got_in_after_waiting": 4}'),
                db.Sample("2026-11-28T00:00:00Z", 1, 6, 0, '{"got_in_after_waiting": 2}'),
                db.Sample("2026-11-28T00:01:00Z", 1, 6, 0, '{"got_in_after_waiting": 1}'),
            ],
        )
    finally:
        conn.close()
    demo = env.request("GET", "/demo/stats.json").json()["demo"]
    assert demo["got_in_after_waiting"] == 7
    assert demo["today"]["got_in_after_waiting"] == 3


def test_the_chart_days_start_at_the_utc_midnight_thirteen_days_back(tmp_path: Path):
    now = MIDNIGHT + timedelta(hours=12)
    first = MIDNIGHT - timedelta(days=stats.CHART_DAYS - 1)
    samples = [
        db.Sample(db.stamp(first - timedelta(minutes=1)), 5, 4, 0, "{}"),
        db.Sample(db.stamp(first), 2, 4, 0, "{}"),
        db.Sample(
            db.stamp(now),
            1,
            4,
            0,
            json.dumps({"turned_away_no_vault": 2, "turned_away_full": 1, "max": 3}),
        ),
    ]
    conn = db.open_stats(tmp_path / "stats.db")
    try:
        db.write(conn, [], [], samples)
        ## without DEMO_MAX in the extra the capacity is the gateway's limit
        assert stats.days(conn, now) == [
            {**DAY, "day": "2026-11-15", "active": 2, "capacity": 4},
            {
                **DAY,
                "day": "2026-11-28",
                "active": 1,
                "capacity": 3,
                "turned_away_no_vault": 2,
                "turned_away_full": 1,
            },
        ]
    finally:
        conn.close()


def test_an_empty_database_shows_zeros_and_says_so(env: Env):
    usage = section(env.request("GET", "/demo").text)
    assert '<span class="value">0</span><span class="label">demo vaults used</span>' in usage
    assert (
        '<span class="value">0</span><span class="label">unexpected errors in 7 days</span>'
        '<span class="today">none today</span>'
    ) in usage
    assert "succeeded" not in usage
    assert "No operations yet." in usage
    assert "No errors so far." in usage
    assert "No days sampled yet." in usage
    assert facts(usage) == [
        ("Time in use", "no demo has ended yet"),
        ("Had to wait", "0 (0 got in, 0 because the demo was full)"),
        ("Left during start", "0"),
    ]
    assert "Start time" not in usage
    assert "Instant starts" not in usage


def write_extras(env: Env, extras: list[dict[str, Any]]) -> None:
    """A capacity sample a minute apart for each extra, the last a minute before NOW."""
    sampled = [
        db.Sample(db.stamp(NOW - timedelta(minutes=len(extras) - i)), 1, 6, 0, json.dumps(extra))
        for i, extra in enumerate(extras)
    ]
    conn = db.open_stats(env.root / "stats.db")
    try:
        db.write(conn, [], [], sampled)
    finally:
        conn.close()


def test_the_secondary_numbers_are_a_short_list_with_the_server_ones_collapsed(env: Env):
    env.demo.usage._now = lambda: NOW
    write_extras(
        env,
        [
            {
                "sessions": 2,
                "turned_away_full": 2,
                "got_in_after_waiting": 1,
                "warm_starts": 1,
                "wait_ms_total": 52600,
                "wait_ms_max": 57700,
                "ended_active": [30, 250, 100],
                "ended_unloaded": 1,
            },
            {"sessions": 1, "wait_ms_total": 26300, "wait_ms_max": 26300, "warm_starts": 2},
        ],
    )
    usage = section(env.request("GET", "/demo").text)
    assert "Totals for the last 200 days. Today starts at midnight UTC." in usage
    part = server(usage)
    assert usage.index("Time in use") < usage.index(part)
    assert facts(usage[: usage.index(part)]) == [("Time in use", "1:40 median, last 3 demos")]
    assert part.startswith(
        '<details class="demo-server">\n    <summary>How this demo server is doing</summary>'
    )
    assert "Numbers about the machine and setup that run this demo, not about bwtidy." in part
    assert facts(part) == [
        ("Had to wait", "2 (1 got in, 2 because the demo was full)"),
        ("Left during start", "1"),
        ("Start time", "26.3 s on average, 57.7 s at most"),
        ("Instant starts", "3 of 3 (a demo was kept ready)"),
    ]
    demo = env.request("GET", "/demo/stats.json").json()["demo"]
    assert demo["warm_starts"] == 3
    assert demo["got_in_after_waiting"] == 1
    ## a refusal for want of a ready vault waits too, but is not the full part
    write_extras(env, [{"turned_away_no_vault": 1}])
    env.demo.usage._at = None
    part = server(section(env.request("GET", "/demo").text))
    assert ("Had to wait", "3 (1 got in, 2 because the demo was full)") in facts(part)


def test_the_chart_legends_keep_their_lines_while_hovering(env: Env):
    page = env.request("GET", "/demo").text
    assert "--card-pad: 2rem;" in page
    assert "margin-inline: calc(-1 * var(--card-pad));" in page
    legend = page.split(".chart .u-legend {", 1)[1].split("}", 1)[0]
    assert "flex-wrap: nowrap;" in legend
    assert ".chart .u-legend.wrap {" in page
    value = page.split(".chart .u-legend .u-value {", 1)[1].split("}", 1)[0]
    assert "font-variant-numeric: tabular-nums;" in value
    assert ".usage .stats-table th," in page
    assert "\n      table {" not in page
    assert "\n      th," not in page
    script = (STATIC / "usage.js").read_text()
    assert "new Date(v * 1000).toISOString().slice(0, 10)" in script
    assert 'label: "Had to wait"' in script
    assert "Turned away" not in script
    assert "no vault ready" not in script
    assert "function fitLegend(plot, widest, width)" in script
    assert "cells[i].style.minWidth = Math.ceil(" in script
    assert 'legend.classList.add("wrap")' in script
    assert "9999" in script


## --- the time demos were actively used

NOW = MIDNIGHT + timedelta(hours=12)
NO_DATA = {"demos": 0, "min": None, "median": None, "average": None, "max": None}


def write_ended(env: Env, ended: list[tuple[datetime, Any, Any]]) -> None:
    """Capacity samples at these times whose extra holds this ended_active and ended_unloaded,
    each left out when it is None."""
    sampled = []
    for at, active, unloaded in ended:
        extra: dict[str, Any] = {"sessions": 0}
        if active is not None:
            extra["ended_active"] = active
        if unloaded is not None:
            extra["ended_unloaded"] = unloaded
        sampled.append(db.Sample(db.stamp(at), 0, 6, 0, json.dumps(extra)))
    conn = db.open_stats(env.root / "stats.db")
    try:
        db.write(conn, [], [], sampled)
    finally:
        conn.close()


def active_time(env: Env) -> dict[str, Any]:
    return env.request("GET", "/demo/stats.json").json()["demo"]["active_time"]


def test_the_time_actively_used_comes_from_the_samples(env: Env):
    env.demo.usage._now = lambda: NOW
    write_ended(
        env,
        [
            (NOW - timedelta(hours=3), [12, 1865], 1),
            (NOW - timedelta(hours=2), [], 0),
            (NOW - timedelta(hours=1), [250], 2),
            ## an extra written before the measure, or by hand, adds nothing
            (NOW - timedelta(minutes=30), None, None),
            (NOW - timedelta(minutes=20), "250", "2"),
            (NOW - timedelta(minutes=10), [None, "40", 3.5], None),
        ],
    )
    assert active_time(env) == {
        "demos": 3,
        "min": 12,
        "median": 250,
        "average": 709,
        "max": 1865,
        "never_loaded": 3,
    }
    usage = section(env.request("GET", "/demo").text)
    assert ("Time in use", "4:10 median, last 3 demos") in facts(usage)
    assert ("Left during start", "3") in facts(usage)
    ## a long demo shows its hours
    assert stats.clock(1865) == "31:05"
    assert stats.clock(3600 + 61) == "1:01:01"


def test_without_a_demo_that_never_loaded_the_line_says_nothing_of_it(env: Env):
    env.demo.usage._now = lambda: NOW
    write_ended(env, [(NOW - timedelta(hours=1), [0, 60], 0)])
    assert active_time(env) == {
        "demos": 2,
        "min": 0,
        "median": 30,
        "average": 30,
        "max": 60,
        "never_loaded": 0,
    }
    usage = section(env.request("GET", "/demo").text)
    assert ("Time in use", "0:30 median, last 2 demos") in facts(usage)
    assert ("Left during start", "0") in facts(usage)


def test_only_the_demos_that_ended_last_count_newest_first(tmp_path: Path):
    with stats_env(tmp_path, stats_demos=3) as env:
        env.demo.usage._now = lambda: NOW
        write_ended(
            env,
            [
                (NOW - timedelta(hours=3), [1000, 2000], 0),
                ## the same time twice: the one written later is the newer
                (NOW - timedelta(hours=2), [30], 0),
                (NOW - timedelta(hours=2), [60], 0),
                ## within a sample the demo that ended last is the last entry
                (NOW - timedelta(hours=1), [90, 120], 0),
            ],
        )
        assert active_time(env) == {
            "demos": 3,
            "min": 60,
            "median": 90,
            "average": 90,
            "max": 120,
            "never_loaded": 0,
        }
        env.demo.usage.demos = 4
        env.demo.usage._at = None
        assert active_time(env)["min"] == 30
        env.demo.usage.demos = 5
        env.demo.usage._at = None
        assert active_time(env)["max"] == 2000
        usage = section(env.request("GET", "/demo").text)
    assert ("Time in use", "1:30 median, last 5 demos") in facts(usage)


def test_samples_older_than_the_200_days_do_not_count(env: Env):
    env.demo.usage._now = lambda: NOW
    write_ended(
        env,
        [
            (NOW - timedelta(days=stats.DAYS, hours=1), [999], 4),
            (NOW - timedelta(days=1), [45], 1),
        ],
    )
    assert active_time(env) == {
        "demos": 1,
        "min": 45,
        "median": 45,
        "average": 45,
        "max": 45,
        "never_loaded": 1,
    }
    usage = section(env.request("GET", "/demo").text)
    assert ("Time in use", "0:45 median, last 1 demo") in facts(usage)
    assert ("Left during start", "1") in facts(usage)


def test_demos_that_never_loaded_show_without_one_that_did(env: Env):
    env.demo.usage._now = lambda: NOW
    write_ended(env, [(NOW - timedelta(hours=1), [], 2)])
    assert active_time(env) == {**NO_DATA, "never_loaded": 2}
    usage = section(env.request("GET", "/demo").text)
    assert ("Time in use", "no demo has ended yet") in facts(usage)
    assert ("Left during start", "2") in facts(usage)


def test_no_ended_demo_says_so(env: Env):
    env.demo.usage._now = lambda: NOW
    assert active_time(env) == {**NO_DATA, "never_loaded": 0}
    usage = section(env.request("GET", "/demo").text)
    assert ("Time in use", "no demo has ended yet") in facts(usage)


def test_the_start_page_keeps_its_notes_with_the_usage(env: Env):
    page = env.request("GET", "/demo?note=full").text
    assert NOTES["full"] in page
    assert page.index("Start demo") < page.index('<section class="card usage"')


## --- the unexpected errors and their window


def seen(at: datetime, fingerprint: str, kind: str, version: str = "B") -> db.ErrorSeen:
    return db.ErrorSeen(db.stamp(at), fingerprint, kind, "[]", "ui", "GET /api/grid", version)


def versioned(at: datetime, version: str) -> db.Event:
    return db.Event(db.stamp(at), "a", "ui", "GET /api/grid", True, 200, 10, version)


def usage_of(
    tmp_path: Path, events: list[db.Event], errors: list[db.ErrorSeen]
) -> tuple[dict[str, Any], str, dict[str, tuple[str, str]]]:
    """What /demo/stats.json answers at NOW, the Usage section and its tiles by label."""
    conn = db.open_stats(tmp_path / "stats.db")
    try:
        db.write(conn, events, errors, [])
    finally:
        conn.close()
    usage = stats.read_usage(tmp_path / "stats.db", NOW)
    page = stats.render(usage)
    tiles = re.findall(
        r'<span class="value">(.*?)</span><span class="label">(.*?)</span>'
        r'<span class="today">(.*?)</span>',
        page,
    )
    return usage, page, {label: (value, today) for value, label, today in tiles}


def test_the_errors_cover_7_days_when_the_version_is_newer(tmp_path: Path):
    events = [versioned(NOW - timedelta(days=30), "A"), versioned(NOW - timedelta(days=2), "B")]
    errors = [
        seen(NOW - timedelta(days=10), "1" * 64, "KeyError", "A"),
        seen(NOW - timedelta(days=5), "2" * 64, "ValueError", "A"),
        seen(NOW - timedelta(days=5), "2" * 64, "ValueError", "A"),
    ]
    usage, page, tiles = usage_of(tmp_path, events, errors)
    assert usage["demo"]["errors_window"] == {
        "since": db.stamp(NOW - timedelta(days=7)),
        "version": None,
    }
    assert tiles["unexpected errors in 7 days"] == ("2", "none today")
    assert cells(page, "Errors by operation") == [
        ["Web UI", "Load the vault grid", "ValueError", "2"]
    ]
    assert "how often it happened,\n    in the last 7 days.</p>" in page


def test_the_errors_cover_the_running_version_when_it_is_older(tmp_path: Path):
    events = [versioned(NOW - timedelta(days=30), "A"), versioned(NOW - timedelta(days=20), "B")]
    errors = [
        seen(NOW - timedelta(days=25), "1" * 64, "KeyError", "A"),
        seen(NOW - timedelta(days=15), "2" * 64, "ValueError"),
    ]
    usage, page, tiles = usage_of(tmp_path, events, errors)
    assert usage["demo"]["errors_window"] == {
        "since": db.stamp(NOW - timedelta(days=20)),
        "version": "B",
    }
    assert tiles["unexpected error since B"] == ("1", "none today")
    assert cells(page, "Errors by operation") == [
        ["Web UI", "Load the vault grid", "ValueError", "1"]
    ]
    assert "how often it happened,\n    since B.</p>" in page
    assert usage["errors"] == [
        {"channel": "ui", "operation": "GET /api/grid", "type": "ValueError", "count": 1}
    ]


def test_the_errors_window_never_starts_before_the_200_days(tmp_path: Path):
    events = [versioned(NOW - timedelta(days=stats.DAYS + 5), "B"), versioned(NOW, "B")]
    usage, _, _ = usage_of(tmp_path, events, [])
    assert usage["demo"]["errors_window"] == {
        "since": db.stamp(NOW - timedelta(days=stats.DAYS)),
        "version": "B",
    }


def test_an_error_seen_today_shows_when_it_was_last_seen(tmp_path: Path):
    yesterday = seen(MIDNIGHT - timedelta(hours=3), "1" * 64, "KeyError")
    usage, _, tiles = usage_of(tmp_path, [versioned(NOW, "B")], [yesterday])
    assert usage["demo"]["today"]["errors_last_seen"] is None
    assert tiles["unexpected error in 7 days"] == ("1", "none today")
    again = seen(MIDNIGHT + timedelta(hours=9, minutes=5), "1" * 64, "KeyError")
    usage, _, tiles = usage_of(tmp_path, [], [again])
    assert usage["demo"]["today"]["errors_last_seen"] == "2026-11-28T09:05:00Z"
    assert tiles["unexpected errors in 7 days"] == ("2", "last at 09:05 UTC")


def test_the_operations_keep_their_200_days(tmp_path: Path):
    events = [versioned(NOW - timedelta(days=100), "A"), versioned(NOW, "B")]
    usage, page, _ = usage_of(tmp_path, events, [])
    assert usage["totals"]["ok"] == 2
    assert cells(page, "Operations by channel") == [
        ["Web UI", "Load the vault grid", "2", "0", "0"]
    ]


def event(channel: str, operation: str, status: int, ok: bool | None = None) -> db.Event:
    ok = 200 <= status < 400 if ok is None else ok
    return db.Event(db.stamp(NOW), VAULT_ID, channel, operation, ok, status, 10, "B")


def notes(page: str) -> list[tuple[str, str]]:
    """The notes under the operations table, each with its number."""
    return re.findall(r'<li id="ops-note-(\d+)">(.*?)</li>', page)


def test_a_crash_is_failed_and_the_rest_refused(tmp_path: Path):
    events = [
        event("ui", "POST /api/queue/commit", 409),
        event("ui", "POST /api/queue/commit", 500),
        event("ui", "GET /api/grid", 200),
        event("ui", "GET /api/grid", 304),
        ## an MCP call with a JSON-RPC error is refused, its HTTP status is 200
        event("mcp", "list_items", 200, ok=False),
    ]
    usage, page, _ = usage_of(tmp_path, events, [])
    assert cells(page, "Operations by channel") == [
        ["MCP", "list_items", "0", "1", "0"],
        ["Web UI", "Load the vault grid", "2", "0", "0"],
        ["Web UI", "Apply approved changes", "0", "1", "1"],
    ]
    assert usage["demo"]["not_ok"] == [
        {"channel": "mcp", "operation": "list_items", "status": 200, "count": 1},
        {"channel": "ui", "operation": "POST /api/queue/commit", "status": 409, "count": 1},
        {"channel": "ui", "operation": "POST /api/queue/commit", "status": 500, "count": 1},
    ]
    ## the 409 of another operation has no reason
    assert "<sup>" not in page
    assert notes(page) == []
    assert stats.OPERATIONS_NOTE in page


def test_a_refused_mcp_toggle_explains_itself_under_the_table(tmp_path: Path):
    events = [
        event("ui", "POST /api/mcp", 409),
        event("ui", "POST /api/mcp", 409),
        event("ui", "POST /api/mcp", 200),
    ]
    _, page, _ = usage_of(tmp_path, events, [])
    reason = stats.REASONS["ui", "POST /api/mcp", 409]
    assert reason.startswith("Turning MCP on needs an MCP token that has not expired.")
    assert cells(page, "Operations by channel") == [
        ["Web UI", "Turn MCP on or off", "1", "21", "0"]
    ]
    assert (
        f'<td class="num"><span title="{reason}">2</span>'
        '<sup><a href="#ops-note-1">1</a></sup></td>'
    ) in page
    assert notes(page) == [("1", reason)]
    ## the general note comes first, the list after it
    assert page.index(stats.OPERATIONS_NOTE) < page.index('<ol class="ops-notes">')


def test_unrecognized_operations_are_named_by_channel_with_notes_in_table_order(
    tmp_path: Path,
):
    events = [
        event("ui", "other", 404),
        event("ui", "other", 404),
        event("ui", "other", 405),
        event("ui", "other", 200),
        event("ui", "POST /api/mcp", 409),
        event("mcp", "other", 200, ok=False),
    ]
    _, page, _ = usage_of(tmp_path, events, [])
    assert cells(page, "Operations by channel") == [
        ["MCP", "Unrecognized MCP call1", "0", "1", "0"],
        ["Web UI", "Unrecognized API request2", "1", "3", "0"],
        ["Web UI", "Turn MCP on or off", "0", "13", "0"],
    ]
    assert notes(page) == [
        ("1", "An MCP request whose tool or method this version of bwtidy does not know."),
        (
            "2",
            "A request to the web UI&#x27;s API that this version of bwtidy has no route for."
            " 2 to a path that does not exist (404),"
            " 1 with a method the path does not take (405), 1 answered.",
        ),
        ("3", html.escape(stats.REASONS["ui", "POST /api/mcp", 409])),
    ]
    assert 'Unrecognized API request</span><sup><a href="#ops-note-2">2</a></sup>' in page
    assert "<code>other</code>" not in page


def test_an_unrecognized_request_names_only_the_statuses_it_had(tmp_path: Path):
    _, page, _ = usage_of(tmp_path, [event("ui", "other", 404)], [])
    assert notes(page) == [
        (
            "1",
            "A request to the web UI&#x27;s API that this version of bwtidy has no route for."
            " 1 to a path that does not exist (404).",
        )
    ]


def test_the_not_ok_counts_hold_no_vault_id(env: Env):
    env.gateway.recorder._now = env.demo.usage._now = lambda: MIDNIGHT
    cookies = env.start()
    env.request("GET", "/api/no-such-route", cookies)
    flush(env)
    conn = db.open_stats(env.root / "stats.db")
    try:
        db.write(conn, [event("ui", "POST /api/mcp", 409)], [], [])
    finally:
        conn.close()
    answer = env.request("GET", "/demo/stats.json")
    not_ok = answer.json()["demo"]["not_ok"]
    assert not_ok
    assert all(set(row) == {"channel", "operation", "status", "count"} for row in not_ok)
    page = env.request("GET", "/demo").text
    for value in (VAULT_ID, "amber", email("amber")):
        assert value not in answer.text
        assert value not in page


## --- the static files and the vendored uPlot


def vendored() -> dict[str, str]:
    text = (STATIC / "uplot" / "VENDORED.md").read_text()
    return dict(re.findall(r"^\| `([\w.]+)` +\| `([0-9a-f]{128})` \|$", text, re.MULTILINE))


def test_the_vendored_uplot_files_match_their_sha512():
    sums = vendored()
    assert set(sums) == {"uPlot.iife.min.js", "uPlot.min.css"}
    for name, expected in sums.items():
        assert hashlib.sha512((STATIC / "uplot" / name).read_bytes()).hexdigest() == expected
    text = (STATIC / "uplot" / "VENDORED.md").read_text()
    version = re.search(r"^- Version: (1\.6\.\d+)$", text, re.MULTILINE)
    assert version
    assert f"uplot-{version[1]}.tgz" in text
    assert f"(v{version[1]})" in (STATIC / "uplot" / "uPlot.iife.min.js").read_text()[:100]


def test_the_wrapper_serves_its_static_files_and_nothing_else(env: Env):
    for name, kind in gateway.STATIC.items():
        answer = env.request("GET", f"/demo/static/{name}")
        assert answer.status_code == 200, name
        assert answer.headers["content-type"] == kind
        assert answer.content == (STATIC / name).read_bytes()
    for name in ("uplot/VENDORED.md", "templates/start.html", "uplot", "x.js"):
        assert env.request("GET", f"/demo/static/{name}").status_code == 404, name


def test_the_page_loads_nothing_from_another_host(env: Env):
    env.demo.usage._now = lambda: MIDNIGHT
    seed(env, MIDNIGHT)
    page = env.request("GET", "/demo").text
    assert re.findall(r'(?<![\w-])(?:src|href)="([^"]+)"', page) == [
        "/demo/static/uplot/uPlot.min.css",
        "/demo/static/start.js",
        "/demo/static/uplot/uPlot.iife.min.js",
        "/demo/static/usage.js",
    ]
    script = (STATIC / "usage.js").read_text()
    assert "http" not in script.replace("https://", "")


## --- compose and the edge


def test_compose_keeps_the_stats_on_a_volume_of_their_own():
    compose = (ROOT / "compose.demo.yaml").read_text()
    assert '      BWTIDY_STATS: "1"\n' in compose
    assert "      BWTIDY_STATS_DB: /stats/stats.db\n" in compose
    assert "      - stats:/stats\n" in compose
    assert re.search(r"^volumes:\n(?:  .*\n)*  stats:\n", compose, re.MULTILINE)


def test_the_edge_keeps_no_access_log_but_its_error_log():
    config = (ROOT / "demo" / "edge" / "default.conf.template").read_text()
    assert "    access_log off;\n" in config
    assert "error_log" not in config


def test_the_chart_leaves_the_warm_sessions_out_of_the_sessions_at_once(tmp_path: Path):
    now = MIDNIGHT + timedelta(hours=12)
    samples = [
        db.Sample(db.stamp(now - timedelta(hours=2)), 3, 4, 0, json.dumps({"warm": 1})),
        db.Sample(db.stamp(now - timedelta(hours=1)), 1, 4, 0, json.dumps({"warm": 2})),
        db.Sample(db.stamp(now), 1, 4, 0, "{}"),
    ]
    conn = db.open_stats(tmp_path / "stats.db")
    try:
        db.write(conn, [], [], samples)
        assert [day["active"] for day in stats.days(conn, now)] == [2]
        db.write(conn, [], [], [db.Sample(db.stamp(now + timedelta(minutes=1)), 4, 4, 0, "{}")])
        assert [day["active"] for day in stats.days(conn, now)] == [4]
    finally:
        conn.close()


def test_a_lone_warm_session_shows_no_session_at_once(tmp_path: Path):
    now = MIDNIGHT + timedelta(hours=12)
    conn = db.open_stats(tmp_path / "stats.db")
    try:
        db.write(conn, [], [], [db.Sample(db.stamp(now), 1, 4, 0, json.dumps({"warm": 2}))])
        assert [day["active"] for day in stats.days(conn, now)] == [0]
    finally:
        conn.close()
