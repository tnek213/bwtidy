"""The demo's usage stats (dev/demo.md, Usage stats): what it adds to bwtidy's, and the panel.

bwtidy's gateway records them. The demo labels each account's events
with its four-word vault id, and adds to every capacity sample what only the demo knows: the
vaults started and the visitors turned away since the last sample (no vault ready or the demo
full), how long the starts took, how long the demos that ended were actively used in the browser
and how many never loaded, and the controller's ready and building vaults and DEMO_MAX.

The panel under the start page and GET /demo/stats.json show aggregates only: no vault id, no
visitor's own timeline, no frames and no fingerprints. Both read one summary, made at most once
per CACHE_SECONDS. A start page render also adds one to the recorder's UTC day count.
"""

import asyncio
import html
import logging
import sqlite3
import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from bwtidy.gateway.accounts import AccountKey
from bwtidy.stats.db import read_stats, stamp
from bwtidy.stats.labels import UI_OPERATION_LABELS
from bwtidy.stats.parse import MCP, OTHER, UI
from bwtidy.stats.summary import summary

log = logging.getLogger(__name__)

## what the summary covers: the 200 days bwtidy keeps every event of
DAYS = 200
## the shortest window of the errors tile and table, longer while one version runs
ERRORS_DAYS = 7
## what the chart shows, a bar per UTC day
CHART_DAYS = 14
CACHE_SECONDS = 60.0
## why bwtidy refuses an operation with a status, for the notes under the operations table
REASONS = {
    (UI, "POST /api/mcp", 409): (
        "Turning MCP on needs an MCP token that has not expired."
        " A visitor who turns it on before making a token is refused."
    ),
}
## the names of bwtidy's OTHER operation by channel, and their notes
UNRECOGNIZED = {UI: "Unrecognized API request", MCP: "Unrecognized MCP call"}
UNRECOGNIZED_NOTES = {
    UI: "A request to the web UI's API that this version of bwtidy has no route for.",
    MCP: "An MCP request whose tool or method this version of bwtidy does not know.",
}
OPERATIONS_NOTE = (
    "Refused means bwtidy answered that it could not do what was asked,"
    " for example because a step was missing."
    " Failed means bwtidy ran into an error it did not expect, listed under Errors below."
)
## how often the controller's counts are asked for, so a sample is never far behind them
STATUS_EVERY = 20.0
CHANNELS = {UI: "Web UI", MCP: "MCP"}
LINE = (
    "The demo counts start page views and anonymous usage. "
    "It stores no addresses and nothing you type."
)
UNAVAILABLE = "The usage numbers cannot be shown right now."
## the controller's counts a sample keeps, by their name in GET /status
STATUS_FIELDS = ("ready", "building", "max")
## how many of the demos that ended last the active time covers (DEMO_STATS_DEMOS)
DEMOS = 30
## what one kind=active report of activity.js adds, its tick
ACTIVE_TICK = 30
## the least wall clock between two reports that count, so no client adds more than real time
ACTIVE_GAP = 25.0


@dataclass
class Activity:
    """What activity.js reported of one handed-out demo, in RAM until the demo ends."""

    loaded: bool = False
    active: int = 0
    ## the monotonic time of the last kind=active report that counted
    last: float | None = None

    def report(self, kind: str, now: float) -> None:
        if kind == "load":
            self.loaded = True
        elif kind == "active" and (self.last is None or now - self.last >= ACTIVE_GAP):
            self.active += ACTIVE_TICK
            self.last = now


def vault_id(key: AccountKey) -> str:
    """The label of a demo account's events: its four-word vault id, the email's local part."""
    return key.email.partition("@")[0]


class Counters:
    """What the demo saw since the last capacity sample, in RAM. extra() takes it."""

    def __init__(self, warm: Callable[[], int] = lambda: 0) -> None:
        ## the warm sessions now (ready or being warmed), which are no visitors
        self.warm = warm
        self.sessions = 0
        self.no_vault = 0
        self.full = 0
        self.got_in = 0
        self.warm_starts = 0
        self.wait_ms_total = 0
        self.wait_ms_max = 0
        ## the active seconds of the demos that loaded and ended, and the count of those that
        ## never loaded
        self.ended_active: list[int] = []
        self.ended_unloaded = 0
        ## the controller's last counts, None while it does not answer
        self.status: dict[str, int] | None = None

    def started(self, seconds: float) -> None:
        """A visitor got a vault, after waiting this long on the start page."""
        waited = max(0, round(seconds * 1000))
        self.sessions += 1
        self.wait_ms_total += waited
        self.wait_ms_max = max(self.wait_ms_max, waited)

    def refused(self, *, full: bool) -> None:
        """A start was turned away: the controller had no ready vault, or a cap was reached."""
        if full:
            self.full += 1
        else:
            self.no_vault += 1

    def got_in_after_waiting(self) -> None:
        """A visitor got a vault on a retry."""
        self.got_in += 1

    def warm_started(self) -> None:
        """A visitor got a session that was kept ready."""
        self.warm_starts += 1

    def ended(self, activity: Activity) -> None:
        """A handed-out demo ended, with what its browser reported."""
        if activity.loaded:
            self.ended_active.append(activity.active)
        else:
            self.ended_unloaded += 1

    def extra(self) -> dict[str, Any]:
        """The sample's extra (create_gateway_app's stats_extra), the counts set back to 0."""
        found = {
            "sessions": self.sessions,
            "turned_away_no_vault": self.no_vault,
            "turned_away_full": self.full,
            "got_in_after_waiting": self.got_in,
            "warm_starts": self.warm_starts,
            "wait_ms_total": self.wait_ms_total,
            "wait_ms_max": self.wait_ms_max,
            "ended_active": self.ended_active,
            "ended_unloaded": self.ended_unloaded,
            "warm": self.warm(),
            **(self.status or {}),
        }
        self.sessions = self.no_vault = self.full = self.got_in = self.warm_starts = 0
        self.wait_ms_total = self.wait_ms_max = 0
        self.ended_active = []
        self.ended_unloaded = 0
        return found


def status_counts(data: Any) -> dict[str, int] | None:
    """The fields of the controller's GET /status a sample keeps, None for another answer."""
    if not isinstance(data, dict):
        return None
    found = {name: data.get(name) for name in STATUS_FIELDS}
    if not all(type(value) is int for value in found.values()):
        return None
    return found


def number(name: str) -> str:
    """SQL for an integer of the sample's extra, NULL for anything else."""
    return (
        f"CASE WHEN json_valid(extra) AND json_type(extra, '$.{name}') = 'integer'"
        f" THEN json_extract(extra, '$.{name}') END"
    )


def summed(name: str) -> str:
    """SQL for the sum of an integer of the samples' extra, 0 without any."""
    return f"coalesce(sum({number(name)}), 0)"


def extras(conn: sqlite3.Connection, start: str) -> dict[str, Any]:
    """The demo's own totals of the samples since start."""
    vaults, no_vault, full, got_in, warm, waited, longest = conn.execute(
        f"SELECT coalesce(sum({number('sessions')}), 0), {summed('turned_away_no_vault')},"
        f" {summed('turned_away_full')}, {summed('got_in_after_waiting')},"
        f" {summed('warm_starts')},"
        f" coalesce(sum({number('wait_ms_total')}), 0), max({number('wait_ms_max')})"
        " FROM capacity WHERE at >= ?",
        (start,),
    ).fetchone()
    return {
        "vaults_started": vaults,
        "turned_away_no_vault": no_vault,
        "turned_away_full": full,
        "got_in_after_waiting": got_in,
        "warm_starts": warm,
        "wait_seconds_average": round(waited / vaults / 1000, 1) if vaults else None,
        "wait_seconds_longest": round(longest / 1000, 1) if longest else None,
    }


def not_ok(conn: sqlite3.Connection, start: str) -> list[dict[str, Any]]:
    """The events since start that were not ok, counted by channel, operation and status."""
    rows = conn.execute(
        "SELECT channel, operation, status, count(*) FROM events WHERE at >= ? AND NOT ok"
        " GROUP BY channel, operation, status ORDER BY channel, operation, status",
        (start,),
    ).fetchall()
    return [
        {"channel": channel, "operation": operation, "status": status, "count": count}
        for channel, operation, status, count in rows
    ]


def today(conn: sqlite3.Connection, now: datetime) -> dict[str, Any]:
    """The numbers since midnight UTC."""
    start = stamp(now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0))
    counts = {(UI, 1): 0, (UI, 0): 0, (MCP, 1): 0, (MCP, 0): 0}
    for channel, ok, count in conn.execute(
        "SELECT channel, ok, count(*) FROM events WHERE at >= ? GROUP BY channel, ok", (start,)
    ):
        counts[channel, ok] = counts.get((channel, ok), 0) + count
    found = extras(conn, start)
    errors_last_seen = conn.execute(
        "SELECT max(last_seen) FROM errors WHERE last_seen >= ?", (start,)
    ).fetchone()[0]
    return {
        "since": start,
        "vaults_started": found["vaults_started"],
        "turned_away_no_vault": found["turned_away_no_vault"],
        "turned_away_full": found["turned_away_full"],
        "got_in_after_waiting": found["got_in_after_waiting"],
        "ui_operations": counts[UI, 1] + counts[UI, 0],
        "mcp_operations": counts[MCP, 1] + counts[MCP, 0],
        "ok": sum(count for (_, ok), count in counts.items() if ok),
        "failed": sum(count for (_, ok), count in counts.items() if not ok),
        "errors_last_seen": errors_last_seen,
    }


def errors_window(conn: sqlite3.Connection, now: datetime) -> dict[str, Any]:
    """Where the errors tile and table start: the earlier of ERRORS_DAYS ago and the first
    event of the newest event's version, never before DAYS ago. version names the version
    when its first event won, else it is None."""
    week = stamp(now - timedelta(days=ERRORS_DAYS))
    newest = conn.execute("SELECT version FROM events ORDER BY at DESC LIMIT 1").fetchone()
    if newest is None:
        return {"since": week, "version": None}
    first = conn.execute("SELECT min(at) FROM events WHERE version = ?", newest).fetchone()[0]
    first = max(first, stamp(now - timedelta(days=DAYS)))
    if first < week:
        return {"since": first, "version": newest[0]}
    return {"since": week, "version": None}


def window_errors(conn: sqlite3.Connection, start: str) -> list[dict[str, Any]]:
    """The errors by operation and type last seen since start, each with its whole count."""
    rows = conn.execute(
        "SELECT channel, operation, exception_type, sum(count) AS total FROM errors"
        " WHERE last_seen >= ? GROUP BY channel, operation, exception_type"
        " ORDER BY total DESC, channel, operation, exception_type",
        (start,),
    ).fetchall()
    return [
        {"channel": channel, "operation": operation, "type": kind, "count": count}
        for channel, operation, kind, count in rows
    ]


def days(conn: sqlite3.Connection, now: datetime) -> list[dict[str, Any]]:
    """Each UTC day of the last CHART_DAYS with a sample, today included: the most sessions at
    once, the most there may be (DEMO_MAX, else the gateway's cap) and the visitors turned away
    because no vault was ready or because the demo was full."""
    midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    ## the warm sessions are workers too, but no visitors
    rows = conn.execute(
        f"SELECT substr(at, 1, 10), max(max(active - coalesce({number('warm')}, 0), 0)),"
        f' max("limit"), max({number("max")}),'
        f" {summed('turned_away_no_vault')}, {summed('turned_away_full')}"
        " FROM capacity WHERE at >= ?"
        " GROUP BY substr(at, 1, 10) ORDER BY 1",
        (stamp(midnight - timedelta(days=CHART_DAYS - 1)),),
    ).fetchall()
    return [
        {
            "day": day,
            "active": active,
            "capacity": demo_max if demo_max is not None else limit,
            "turned_away_no_vault": no_vault,
            "turned_away_full": full,
        }
        for day, active, limit, demo_max, no_vault, full in rows
    ]


def traffic(conn: sqlite3.Connection, now: datetime) -> dict[str, Any]:
    """Page views and starts from the capacity samples still held, grouped by UTC week."""
    day = now.astimezone(UTC).date()
    current_week = day - timedelta(days=day.weekday())
    rows = conn.execute(
        "SELECT day, count, 0 FROM demo_views WHERE day <= ?"
        " UNION ALL"
        f" SELECT substr(at, 1, 10), 0, sum({number('sessions')})"
        " FROM capacity WHERE at < ? GROUP BY substr(at, 1, 10)"
        f" HAVING sum({number('sessions')}) > 0",
        (day.isoformat(), (day + timedelta(days=1)).isoformat()),
    )
    by_week: dict[date, tuple[int, int]] = {}
    views_today = 0
    for date_text, views, starts in rows:
        viewed = date.fromisoformat(date_text)
        if viewed == day:
            views_today += views
        monday = viewed - timedelta(days=viewed.weekday())
        week_views, week_starts = by_week.get(monday, (0, 0))
        by_week[monday] = week_views + views, week_starts + starts

    weeks = []
    week = min(by_week, default=current_week + timedelta(weeks=1))
    while week <= current_week:
        views, starts = by_week.get(week, (0, 0))
        weeks.append({"week": week.isoformat(), "views": views, "starts": starts})
        week += timedelta(weeks=1)
    return {
        "views": sum(views for views, _ in by_week.values()),
        "starts": sum(starts for _, starts in by_week.values()),
        "views_today": views_today,
        "weeks": weeks,
    }


def active_time(conn: sqlite3.Connection, start: str, demos: int) -> dict[str, Any]:
    """How long the demos that ended last were actively used in the browser, in whole seconds:
    the newest demos entries of the samples' ended_active since start. never_loaded sums their
    ended_unloaded. Only the numbers over all of them."""
    ## json_each runs before the WHERE, so a sample without the list gets an empty object
    rows = conn.execute(
        "SELECT item.value FROM capacity, json_each(CASE WHEN json_valid(extra)"
        " AND json_type(extra, '$.ended_active') = 'array' THEN extra ELSE '{}' END,"
        " '$.ended_active') AS item"
        " WHERE at >= ? AND item.type = 'integer'"
        " ORDER BY at DESC, capacity.rowid DESC, item.key DESC LIMIT ?",
        (start, demos),
    ).fetchall()
    durations = [max(0, value) for (value,) in rows]
    (never_loaded,) = conn.execute(
        f"SELECT {summed('ended_unloaded')} FROM capacity WHERE at >= ?", (start,)
    ).fetchone()
    if not durations:
        return {
            "demos": 0,
            "min": None,
            "median": None,
            "average": None,
            "max": None,
            "never_loaded": never_loaded,
        }
    return {
        "demos": len(durations),
        "min": min(durations),
        "median": round(statistics.median(durations)),
        "average": round(statistics.mean(durations)),
        "max": max(durations),
        "never_loaded": never_loaded,
    }


def read_usage(path: Path, now: datetime, demos: int = DEMOS) -> dict[str, Any]:
    """What /demo/stats.json answers and the panel shows: bwtidy's summary of the last DAYS days
    and the demo's own numbers. It never holds a vault id."""
    conn = read_stats(path)
    try:
        conn.execute("BEGIN")
        found = summary(conn, DAYS, now)
        window = errors_window(conn, now)
        return {
            **found,
            "errors": window_errors(conn, window["since"]),
            "demo": {
                "errors_window": window,
                **extras(conn, found["since"]),
                "not_ok": not_ok(conn, found["since"]),
                "active_time": active_time(conn, found["since"], demos),
                "today": today(conn, now),
                "chart_days": CHART_DAYS,
                "days": days(conn, now),
                "traffic": traffic(conn, now),
            },
        }
    finally:
        conn.close()


def utc_now() -> datetime:
    return datetime.now(UTC)


class UsageCache:
    """The usage of read_usage, read again at most once per CACHE_SECONDS. A read that fails
    is None for as long, so a broken file is not tried on every reload either."""

    def __init__(
        self,
        path: Path,
        demos: int = DEMOS,
        ttl: float = CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        self.path = path
        self.demos = demos
        self.ttl = ttl
        self._clock = clock
        self._now = now
        self._value: dict[str, Any] | None = None
        self._at: float | None = None
        self._lock = asyncio.Lock()
        self._failing = False

    def _fresh(self) -> bool:
        return self._at is not None and self._clock() - self._at < self.ttl

    async def get(self) -> dict[str, Any] | None:
        if self._fresh():
            return self._value
        async with self._lock:
            if self._fresh():
                return self._value
            try:
                value = await asyncio.to_thread(read_usage, self.path, self._now(), self.demos)
                self._failing = False
            except Exception as error:
                if not self._failing:
                    text = str(error) if isinstance(error, sqlite3.Error) else ""
                    log.warning("Reading the usage stats failed: %s %s", type(error).__name__, text)
                self._failing = True
                value = None
            self._value, self._at = value, self._clock()
            return value


def count(value: int | None) -> str:
    return f"{value or 0:,}"


def window_words(window: dict[str, Any]) -> str:
    """The errors' window as the tile names it."""
    version = window["version"]
    return f"since {html.escape(version)}" if version else f"in {ERRORS_DAYS} days"


def errors_tile(errors: list[dict[str, Any]], window: dict[str, Any], day: dict[str, Any]) -> str:
    total = sum(error["count"] for error in errors)
    label = f"unexpected error{'' if total == 1 else 's'} {window_words(window)}"
    last = day["errors_last_seen"]
    return tile(count(total), label, f"last at {last[11:16]} UTC" if last else "none today")


def seconds(value: float | None) -> str:
    return "none yet" if value is None else f"{value:g} s"


def clock(value: int) -> str:
    """Whole seconds as M:SS, or H:MM:SS from an hour on."""
    hours, rest = divmod(value, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def time_in_use(active: dict[str, Any]) -> str:
    demos = active["demos"]
    if not demos:
        return "no demo has ended yet"
    return f"{clock(active['median'])} median, last {count(demos)} demo{'' if demos == 1 else 's'}"


def facts_list(rows: list[tuple[str, str]]) -> str:
    items = "".join(f"<dt>{term}</dt><dd>{value}</dd>" for term, value in rows)
    return f'<dl class="facts-list">{items}</dl>'


def server_part(demo: dict[str, Any]) -> str:
    """The collapsed section of the numbers about the machine and setup that run the demo."""
    full = demo["turned_away_full"]
    waited = demo["turned_away_no_vault"] + full
    rows = [
        (
            "Had to wait",
            f"{count(waited)} ({count(demo['got_in_after_waiting'])} got in,"
            f" {count(full)} because the demo was full)",
        ),
        ("Left during start", count(demo["active_time"]["never_loaded"])),
    ]
    if demo["wait_seconds_average"] is not None:
        rows.append(
            (
                "Start time",
                f"{seconds(demo['wait_seconds_average'])} on average,"
                f" {seconds(demo['wait_seconds_longest'])} at most",
            )
        )
    if demo["vaults_started"]:
        rows.append(
            (
                "Instant starts",
                f"{count(demo['warm_starts'])} of {count(demo['vaults_started'])}"
                " (a demo was kept ready)",
            )
        )
    return f"""<details class="demo-server">
    <summary>How this demo server is doing</summary>
    <p class="facts">Numbers about the machine and setup that run this demo, not about bwtidy.</p>
    {facts_list(rows)}
  </details>"""


def tile(value: str, label: str, today_text: str) -> str:
    return (
        f'<div class="tile"><span class="value">{value}</span>'
        f'<span class="label">{label}</span>'
        f'<span class="today">{today_text}</span></div>'
    )


def table(caption: str, head: list[str], rows: list[list[str]], numeric: set[int]) -> str:
    def cell(tag: str, index: int, text: str) -> str:
        kind = ' class="num"' if index in numeric else ""
        return f"<{tag}{kind}>{text}</{tag}>"

    header = "".join(cell("th", i, html.escape(text)) for i, text in enumerate(head))
    body = "".join(
        "<tr>" + "".join(cell("td", i, text) for i, text in enumerate(row)) + "</tr>"
        for row in rows
    )
    return (
        f'<table class="stats-table"><caption class="sr-only">{html.escape(caption)}</caption>'
        f"<thead><tr>{header}</tr></thead><tbody>{body}</tbody></table>"
    )


def operation_label(channel: str, operation: str) -> str:
    if operation == OTHER and channel in UNRECOGNIZED:
        title = html.escape(UNRECOGNIZED_NOTES[channel])
        return f'<span title="{title}">{html.escape(UNRECOGNIZED[channel])}</span>'
    if channel == UI and (label := UI_OPERATION_LABELS.get(operation)):
        return f'<span title="{html.escape(operation)}">{html.escape(label)}</span>'
    return f"<code>{html.escape(operation)}</code>"


def mark(number: int) -> str:
    return f'<sup><a href="#ops-note-{number}">{number}</a></sup>'


def unrecognized_note(channel: str, ok: int, statuses: dict[int, int]) -> str:
    """The note of an OTHER row, for the web UI with its counts by status."""
    note = UNRECOGNIZED_NOTES[channel]
    if channel != UI:
        return note
    parts = [
        f"{count(number)} {words}"
        for number, words in (
            (statuses.get(404, 0), "to a path that does not exist (404)"),
            (statuses.get(405, 0), "with a method the path does not take (405)"),
            (ok, "answered"),
        )
        if number
    ]
    return f"{note} {', '.join(parts)}." if parts else note


def operations_part(usage: dict[str, Any]) -> str:
    """The operations table with its Refused and Failed counts, and the notes under it."""
    statuses: dict[tuple[str, str], dict[int, int]] = {}
    for row in usage["demo"]["not_ok"]:
        found = statuses.setdefault((row["channel"], row["operation"]), {})
        found[row["status"]] = found.get(row["status"], 0) + row["count"]
    notes: list[str] = []

    def noted(text: str, note: str) -> str:
        notes.append(note)
        return f'<span title="{html.escape(note)}">{text}</span>{mark(len(notes))}'

    rows = []
    for op in usage["operations"]:
        channel, operation = op["channel"], op["operation"]
        found = statuses.get((channel, operation), {})
        failed = sum(number for status, number in found.items() if status >= 500)
        refused = max(op["failed"] - failed, 0)
        label = operation_label(channel, operation)
        if operation == OTHER and channel in UNRECOGNIZED:
            note = unrecognized_note(channel, op["ok"], found)
            label = noted(html.escape(UNRECOGNIZED[channel]), note)
        reasons = [
            REASONS[channel, operation, status]
            for status in sorted(found)
            if status < 500 and (channel, operation, status) in REASONS
        ]
        refused_text = count(refused)
        if refused and reasons:
            refused_text = noted(refused_text, " ".join(reasons))
        rows.append(
            [
                html.escape(CHANNELS.get(channel, channel)),
                label,
                count(op["ok"]),
                refused_text,
                count(failed),
            ]
        )
    explained = f'<p class="ops-note">{OPERATIONS_NOTE}</p>'
    if not rows:
        return f"<p>No operations yet.</p>{explained}"
    listed = "".join(
        f'<li id="ops-note-{number}">{html.escape(note)}</li>'
        for number, note in enumerate(notes, 1)
    )
    return (
        table(
            "Operations by channel",
            ["Channel", "Operation", "Succeeded", "Refused", "Failed"],
            rows,
            {2, 3, 4},
        )
        + explained
        + (f'<ol class="ops-notes">{listed}</ol>' if notes else "")
    )


WEEKLY_TITLE = "Start page views and demos started per week"


def render_traffic(traffic: dict[str, Any], starts_today: int) -> str:
    figures = tile(
        count(traffic["views"]),
        "Start page views",
        f"All time · {count(traffic['views_today'])} today",
    ) + tile(
        count(traffic["starts"]),
        "Demos started",
        f"All time · {count(starts_today)} today",
    )
    weekly_table = table(
        WEEKLY_TITLE,
        ["Week of (UTC)", "Start page views", "Demos started"],
        [
            [html.escape(row["week"]), count(row["views"]), count(row["starts"])]
            for row in traffic["weeks"]
        ],
        {1, 2},
    )
    return f"""<details id="usage-extra">
    <summary>Extra</summary>
    <div class="tiles traffic-tiles">{figures}</div>
    <h3>{WEEKLY_TITLE}</h3>
    <div id="traffic-chart" class="chart" aria-hidden="true" hidden></div>
    <p>Start page views count from when tracking began.
      Demos started go back as far as the stored samples.</p>
    <details>
      <summary>The chart as a table</summary>
      {weekly_table if traffic["weeks"] else "<p>No start page views or demos started yet.</p>"}
    </details>
  </details>"""


def render(usage: dict[str, Any] | None) -> str:
    """The Usage section of the start page, numbers and tables in the HTML itself. The chart is
    drawn over it by usage.js, a page without JavaScript loses nothing but the picture."""
    if usage is None:
        return (
            '<section class="card usage" aria-labelledby="usage-title">'
            f'<h2 id="usage-title">Usage</h2><p>{LINE}</p><p class="note">{UNAVAILABLE}</p>'
            "</section>"
        )
    totals = usage["totals"]
    demo = usage["demo"]
    day = demo["today"]
    tiles = "".join(
        [
            tile(
                count(demo["vaults_started"]),
                "demo vaults used",
                f"{count(day['vaults_started'])} today",
            ),
            tile(
                count(totals["ui_operations"]),
                "UI operations",
                f"{count(day['ui_operations'])} today",
            ),
            tile(
                count(totals["mcp_operations"]),
                "MCP calls",
                f"{count(day['mcp_operations'])} today",
            ),
            errors_tile(usage["errors"], demo["errors_window"], day),
        ]
    )
    chart_rows = [
        [
            html.escape(row["day"]),
            count(row["active"]),
            count(row["capacity"]),
            count(row["turned_away_no_vault"]),
            count(row["turned_away_full"]),
        ]
        for row in demo["days"]
    ]
    chart_table = (
        table(
            "Sessions per day",
            ["Day (UTC)", "Most at once", "Capacity", "No vault ready", "Full"],
            chart_rows,
            {1, 2, 3, 4},
        )
        if chart_rows
        else "<p>No days sampled yet.</p>"
    )
    errors = [
        [
            html.escape(CHANNELS.get(error["channel"], error["channel"])),
            operation_label(error["channel"], error["operation"]),
            f"<code>{html.escape(error['type'])}</code>",
            count(error["count"]),
        ]
        for error in usage["errors"]
    ]
    errors_table = (
        table("Errors by operation", ["Channel", "Operation", "Error", "Times"], errors, {3})
        if errors
        else "<p>No errors so far.</p>"
    )
    window = demo["errors_window"]
    covers = (
        f"since {html.escape(window['version'])}"
        if window["version"]
        else f"in the last {ERRORS_DAYS} days"
    )
    chart_days = demo["chart_days"]
    return f"""<section class="card usage" aria-labelledby="usage-title">
  <h2 id="usage-title">Usage</h2>
  <p>{LINE}</p>
  <div class="tiles">{tiles}</div>
  <p class="facts">Totals for the last {usage["days"]} days. Today starts at midnight UTC.</p>
  {facts_list([("Time in use", time_in_use(demo["active_time"]))])}
  {server_part(demo)}
  <h3>Most sessions at once per day, last {chart_days} days</h3>
  <div id="usage-chart" class="chart" data-src="/demo/stats.json" aria-hidden="true" hidden></div>
  <details>
    <summary>The chart as a table</summary>
    {chart_table}
  </details>
  <h3>Operations</h3>
  {operations_part(usage)}
  <h3>Errors</h3>
  <p>Per operation, the type of an error bwtidy did not expect and how often it happened,
    {covers}.</p>
  {errors_table}
  {render_traffic(demo["traffic"], day["vaults_started"])}
</section>
<script src="/demo/static/uplot/uPlot.iife.min.js" defer></script>
<script src="/demo/static/usage.js" defer></script>"""


def head() -> str:
    """What the start page's head gets with the stats on: uPlot's stylesheet."""
    return '<link rel="stylesheet" href="/demo/static/uplot/uPlot.min.css" />'
