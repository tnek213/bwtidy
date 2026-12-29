"""The demo's gateway (bwtidy-demo-gateway): bwtidy's gateway with no login forms (dev/demo.md).

It wraps `create_gateway_app` with a router of its own and the worker exit hook, and adds an
outer middleware that runs before the gateway's proxy:

- `GET /demo` is the start page. `POST /demo/start` hands out a warm session (DEMO_WARM are
  logged in ahead of time and kept alive), else takes a ready vault from the controller, logs its
  worker in server side and answers 303 to / with both cookies. A repeated post of the form's
  start id joins the same start. `POST /demo/end` and `DELETE /gateway/account` end the
  demo.
- Every route that takes a server, an email or a password from the browser answers 403, and
  `POST /api/mcp/token` asks for a token of at most one day.
- `/` and `/index.html` are the frontend with the demo banner, or 303 to /demo without the
  routing cookie of a live demo.
- With BWTIDY_STATS=1 the events carry the vault id, each capacity sample the demo's own
  numbers, and the start page shows the usage below its button (bwtidy_demo.stats). The app's
  page loads activity.js, which reports to `POST /demo/activity` that it loaded and when it was
  used.
- When a worker exits, its account directory with its backups goes and the controller deletes
  the Vaultwarden user. The same happens at the start for every directory left from before, and
  a demo older than DEMO_SESSION_MAX is stopped whatever its activity.

The vault's password never leaves this process: no page, no log line, no cookie holds it.
"""

import asyncio
import contextlib
import hmac
import html
import json
import logging
import re
import secrets
import string
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Coroutine, Iterable
from dataclasses import dataclass, field
from http.cookies import CookieError, SimpleCookie
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote_plus

import httpx2 as httpx
import uvicorn
from bwtidy.config import (
    IDLE_TIMEOUT,
    Policy,
    SettingsError,
    env_count,
    env_seconds,
    env_text,
)
from bwtidy.gateway.accounts import (
    TEMPORARY_PREFIX,
    AccountError,
    AccountKey,
    LimitError,
    account_key,
    normalize_server,
)
from bwtidy.gateway.app import REQUEST_DRAIN, Gateway, create_gateway_app
from bwtidy.gateway.headers import SecurityHeadersMiddleware
from bwtidy.gateway.settings import GatewaySettings
from bwtidy.gateway.workers import Worker, WorkerStartError
from bwtidy.logs import setup_logging, uvicorn_log_config
from bwtidy.protocol import (
    ACCOUNT_COOKIE,
    CONSENT_ACCEPTED,
    CONSENT_COOKIE,
    CONSENT_REQUIRED,
    LOGIN_HEADER,
    SESSION_COOKIE,
)
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from bwtidy_demo import init, stats
from bwtidy_demo.controller import DOMAIN, SERVER

log = logging.getLogger(__name__)

START_PAGE = "/demo"
STATS_PATH = "/demo/stats.json"
STATIC_PATH = "/demo/static"
## the files GET /demo/static/NAME serves, from the package's static folder
STATIC = {
    "activity.js": "text/javascript; charset=utf-8",
    "start.js": "text/javascript; charset=utf-8",
    "uplot/uPlot.iife.min.js": "text/javascript; charset=utf-8",
    "uplot/uPlot.min.css": "text/css; charset=utf-8",
    "usage.js": "text/javascript; charset=utf-8",
}
START_PATH = "/demo/start"
END_PATH = "/demo/end"
ACTIVITY_PATH = "/demo/activity"
CONSENT_PATH = "/demo/consent"
CONSENT_MAX_AGE = 365 * 24 * 60 * 60
## the cookie that leaves a browser out of the usage stats, its value DEMO_UNCOUNTED_KEY
UNCOUNTED_COOKIE = "bwtidy_demo_uncounted"
UNCOUNTED_KEY = re.compile(r"[A-Za-z0-9_-]{16,}")
ACCOUNT_PATH = "/gateway/account"
MCP_TOKEN_PATH = "/api/mcp/token"
## a demo ends after this many seconds, whatever its activity (DEMO_SESSION_MAX)
SESSION_MAX = 2700.0
## the most demos DEMO_STATS_DEMOS may name
STATS_DEMOS_MAX = 1000
## how often the hard maximum is checked
MAX_POLL = 10.0
## the server side login: how often its output is polled, how long it may take in all and how
## long one request to the worker may take
LOGIN_POLL = 0.25
LOGIN_TIMEOUT = 120.0
STEP_TIMEOUT = 60.0
## a release the controller answers 502 (Vaultwarden refused) or never answers is tried again,
## waiting RELEASE_WAIT, then twice as long each time
RELEASE_TRIES = 5
RELEASE_WAIT = 1.0
MCP_TOKEN_DAYS = 1
## the body of POST /api/mcp/token is a few bytes, anything far larger is refused
TOKEN_BODY_LIMIT = 4096
## the body of POST /demo/start holds only the form's start id
START_BODY_LIMIT = 1024
## the start id the start page's form carries: secrets.token_urlsafe(24) is 32 of these
START_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")
## a start's id is forgotten this many seconds after its start finished
START_FORGET = 120.0
## the most start ids held at once
START_IDS_MAX = 1000
## the sessions kept warm by default (DEMO_WARM) and the most DEMO_WARM may name
WARM = 1
WARM_MAX = 6
## a warm session's keep-alive: a heartbeat this often, and GET /api/session (activity) this often
WARM_HEARTBEAT = 30.0
WARM_ACTIVITY = 300.0
## a warming that failed is tried again after WARM_RETRY, then twice as long up to WARM_RETRY_MAX
WARM_RETRY = 10.0
WARM_RETRY_MAX = 300.0

REFUSED = "The demo logs you in itself. Start a new demo at /demo."
CROSS_SITE = "Start the demo from its own page at /demo."
TOO_LARGE = "The request body is too large."
## the start page's notes, picked by the query's note: never a text from the request
NOTES = {
    "free": "No demo vault is free right now. Try again in a minute.",
    "full": "The demo is full right now. Try again in a few minutes.",
    "failed": "The demo could not start. Try again in a minute.",
}
## the paths refused with every method, and those refused for POST only (POST
## /api/session/heartbeat and DELETE /api/session keep working)
REFUSED_ANY = ("/api/bw-login", "/api/bw-logout", "/api/account/delete")
## a demo vault's master password never changes, so no earlier one is ever typed either
REFUSED_POST = frozenset(
    {
        ACCOUNT_PATH,
        "/api/session",
        "/api/backups/earlier-password",
        "/api/backups/earlier-password/skip",
    }
)
## the fetch metadata of a start from the demo's own page or typed in the address bar
SAME_SITE = frozenset({"same-origin", "none"})
BODY = re.compile(r"<body\b[^>]*>", re.IGNORECASE)
HEAD = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
ROBOTS_META = '<meta name="robots" content="noindex, nofollow" />'
ACTIVITY_SCRIPT = f'<script src="{STATIC_PATH}/activity.js" defer></script>'
## where a docs page's content starts, the theme's article, else the page's body
DOCS_CONTENT = re.compile(r"<article\b[^>]*md-content__inner[^>]*>", re.IGNORECASE)
DOCS_PATH = "/docs"
MCP_PAGES = ("/docs/tutorial/mcp", "/docs/tutorial/mcp/index.html")


class LoginFailed(Exception):
    """The server side login did not succeed. The text names the step, never a value."""


class DemoFull(Exception):
    """The controller has handed out every vault it may hold (DEMO_MAX)."""


class NoVault(Exception):
    """The controller has no ready vault right now."""


class StartFailed(Exception):
    """A start failed and left nothing behind. Its reason is logged already."""


@dataclass(frozen=True)
class Vault:
    server: str
    email: str
    password: str = field(repr=False)


@dataclass(frozen=True)
class DemoSettings:
    controller_url: str
    controller_token: str = field(repr=False)
    ## the demo's Vaultwarden, normalized: the only server BWTIDY_ALLOWED_SERVERS may hold
    server: str = SERVER
    session_max: float = SESSION_MAX
    ## how many of the demos that ended last the usage's active time covers
    stats_demos: int = stats.DEMOS
    max_poll: float = MAX_POLL
    ## the workers' idle timeout, for the start page's text
    idle_timeout: float = IDLE_TIMEOUT
    ## the public host name (DEMO_HOST, which compose gives bwtidy as BWTIDY_MCP_HOSTS), for
    ## the MCP address in the docs. Empty uses the host of the request.
    public_host: str = ""
    ## the sessions kept logged in ahead of time, inside DEMO_MAX (DEMO_WARM)
    warm: int = WARM
    warm_heartbeat: float = WARM_HEARTBEAT
    warm_activity: float = WARM_ACTIVITY
    ## the key that leaves a browser out of the usage stats (DEMO_UNCOUNTED_KEY), empty for none
    uncounted_key: str = field(default="", repr=False)

    @classmethod
    def from_env(cls) -> "DemoSettings":
        url = env_text("DEMO_CONTROLLER_URL")
        if url is None:
            raise SettingsError(
                "DEMO_CONTROLLER_URL must name the controller, such as http://controller:8100"
            )
        directory = Path(env_text("DEMO_SECRETS") or init.SECRETS_DIR)
        try:
            token = (directory / init.CONTROLLER_TOKEN).read_text().strip()
        except OSError as error:
            raise SettingsError(
                f"DEMO_SECRETS: {init.CONTROLLER_TOKEN} in {directory} cannot be read "
                f"({error.strerror or type(error).__name__})"
            ) from None
        if not token:
            raise SettingsError(f"DEMO_SECRETS: {init.CONTROLLER_TOKEN} in {directory} is empty")
        try:
            server = normalize_server(env_text("DEMO_SERVER") or SERVER)[0]
        except AccountError as error:
            raise SettingsError(f"DEMO_SERVER: {error}") from None
        uncounted_key = env_text("DEMO_UNCOUNTED_KEY") or ""
        if uncounted_key and not UNCOUNTED_KEY.fullmatch(uncounted_key):
            raise SettingsError(
                "DEMO_UNCOUNTED_KEY must be at least 16 characters of A-Z, a-z, 0-9, _ and -"
            )
        return cls(
            controller_url=url.rstrip("/"),
            controller_token=token,
            server=server,
            session_max=env_seconds("DEMO_SESSION_MAX", SESSION_MAX),
            stats_demos=env_count("DEMO_STATS_DEMOS", stats.DEMOS, most=STATS_DEMOS_MAX),
            idle_timeout=Policy.from_env().idle_timeout,
            public_host=(env_text("BWTIDY_MCP_HOSTS") or "").split(",")[0].strip(),
            warm=env_count("DEMO_WARM", WARM, least=0, most=WARM_MAX),
            uncounted_key=uncounted_key,
        )


def read_index(gateway: GatewaySettings, settings: DemoSettings) -> str:
    """The frontend's index.html, after the checks of the settings the demo depends on."""
    if gateway.allowed_servers != {settings.server}:
        raise SettingsError(f"BWTIDY_ALLOWED_SERVERS must hold only {settings.server}")
    if gateway.static_dir is None:
        raise SettingsError("BWTIDY_STATIC_DIR must name the built frontend")
    path = gateway.static_dir / "index.html"
    try:
        index = path.read_text()
    except OSError as error:
        raise SettingsError(
            f"BWTIDY_STATIC_DIR: {path} cannot be read ({error.strerror or type(error).__name__})"
        ) from None
    if BODY.search(index) is None:
        raise SettingsError(f"BWTIDY_STATIC_DIR: {path} has no <body>")
    if HEAD.search(index) is None:
        raise SettingsError(f"BWTIDY_STATIC_DIR: {path} has no <head>")
    return index


def template(name: str) -> str:
    return resources.files("bwtidy_demo").joinpath("templates", name).read_text()


def with_banner(index: str) -> str:
    """index.html with the banner right after its <body>, and the robots meta tag and the
    activity script in its <head>."""
    banner = template("banner.html")
    head = "\n" + ROBOTS_META + "\n" + ACTIVITY_SCRIPT
    index = HEAD.sub(lambda match: match.group(0) + head, index, count=1)
    return BODY.sub(lambda match: match.group(0) + "\n" + banner, index, count=1)


def with_docs_note(page: str, note: str) -> str:
    """A docs page with the note at the top of its content."""
    for pattern in (DOCS_CONTENT, BODY):
        if pattern.search(page):
            return pattern.sub(lambda match: match.group(0) + "\n" + note, page, count=1)
    return page


def duration(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes >= 120 and minutes % 60 == 0:
        return f"{minutes // 60} hours"
    return "1 minute" if minutes == 1 else f"{minutes} minutes"


def canonical(path: str) -> str:
    """The path with its empty and dot segments resolved and no trailing slash.

    The proxy forwards the raw path, and httpx resolves its dot segments, so /api/./bw-login
    reaches the worker as /api/bw-login: every check here compares this form.
    """
    parts: list[str] = []
    for part in path.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/" + "/".join(parts)


def refused(method: str, path: str) -> bool:
    """Whether a request takes a server, an email or a password, or logs bw in or out."""
    if method == "POST" and path in REFUSED_POST:
        return True
    return any(path == prefix or path.startswith(prefix + "/") for prefix in REFUSED_ANY)


def capped_days(body: bytes) -> bytes:
    """The body of POST /api/mcp/token asking for at most MCP_TOKEN_DAYS.

    A missing days, null (no expiry) or more is rewritten to MCP_TOKEN_DAYS. A body that is no
    JSON object goes on as it is, the worker refuses it. An object is written anew, so the
    worker parses exactly what was checked.
    """
    try:
        data = json.loads(body) if body.strip() else {}
    except ValueError:
        return body
    if not isinstance(data, dict):
        return body
    days = data.get("days")
    if days is None or (type(days) is int and days > MCP_TOKEN_DAYS):
        data["days"] = MCP_TOKEN_DAYS
    return json.dumps(data).encode()


class BodyTooLarge(Exception):
    pass


class Disconnected(Exception):
    pass


async def read_body(receive: Receive, limit: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            raise Disconnected()
        chunk = message.get("body", b"")
        size += len(chunk)
        if size > limit:
            raise BodyTooLarge()
        chunks.append(chunk)
        if not message.get("more_body", False):
            return b"".join(chunks)


def with_body(scope: Scope, receive: Receive, body: bytes) -> tuple[Scope, Receive]:
    """The request again with this JSON body in place of the one read."""
    dropped = {b"content-length", b"transfer-encoding", b"content-type"}
    headers = [(name, value) for name, value in scope["headers"] if name.lower() not in dropped]
    headers += [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
    ]
    sent = False

    async def replay() -> Message:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return {**scope, "headers": headers}, replay


async def once(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def call(
    worker: Worker,
    method: str,
    url: str,
    headers: Iterable[tuple[str, str]] = (),
    body: dict[str, Any] | None = None,
) -> tuple[int, httpx.Headers, Any]:
    """One request to the worker over its socket, its answer read and closed."""
    sent = list(headers)
    content = None
    if body is not None:
        data = json.dumps(body).encode()
        sent += [("content-type", "application/json"), ("content-length", str(len(data)))]
        content = once(data)
    answer = await worker.send(method, url, headers=sent, content=content, timeout=STEP_TIMEOUT)
    try:
        raw = await answer.aread()
    finally:
        await answer.aclose()
    try:
        parsed = json.loads(raw) if raw else None
    except ValueError:
        parsed = None
    return answer.status_code, answer.headers, parsed


def session_cookie(headers: httpx.Headers) -> str:
    for header in headers.get_list("set-cookie"):
        cookie: SimpleCookie = SimpleCookie()
        try:
            cookie.load(header)
        except CookieError:
            continue
        if SESSION_COOKIE in cookie:
            return cookie[SESSION_COOKIE].value
    raise LoginFailed("POST /api/bw-login/finish set no session cookie")


async def log_in(worker: Worker, vault: Vault) -> str:
    """Log the worker's bw in and unlock it, the way the login page does. The session cookie.

    dev/demo.md, Start flow: POST /api/bw-login, its output polled until bw exits, then POST
    /api/bw-login/finish.
    """
    login = {"server": vault.server, "email": vault.email, "password": vault.password}
    status, _, data = await call(worker, "POST", "/api/bw-login", body=login)
    if status != 200 or not isinstance(data, dict) or not isinstance(data.get("loginId"), str):
        raise LoginFailed(f"POST /api/bw-login answered {status}")
    header = [(LOGIN_HEADER, data["loginId"])]
    loop = asyncio.get_running_loop()
    deadline = loop.time() + LOGIN_TIMEOUT
    after = 0
    while True:
        url = f"/api/bw-login/output?after={after}"
        status, _, data = await call(worker, "GET", url, header)
        if status != 200 or not isinstance(data, dict):
            raise LoginFailed(f"GET /api/bw-login/output answered {status}")
        after = int(data.get("next") or 0)
        if not data.get("running"):
            break
        if loop.time() > deadline:
            raise LoginFailed("bw login did not end in time")
        await asyncio.sleep(LOGIN_POLL)
    if data.get("exitCode") != 0:
        raise LoginFailed(f"bw login exited with {data.get('exitCode')}")
    status, headers, _ = await call(worker, "POST", "/api/bw-login/finish", header)
    if status != 200:
        raise LoginFailed(f"POST /api/bw-login/finish answered {status}")
    return session_cookie(headers)


@dataclass(eq=False)
class Session:
    """A logged in demo session before its routing cookie: the key, the worker and the session
    cookie, in RAM only. keeper is its keep-alive task while it waits warm."""

    key: AccountKey
    worker: Worker
    cookie: str = field(repr=False)
    keeper: asyncio.Task[None] | None = None


## what one start flow yields: the note of `noted`, or the routing token and the session cookie
Outcome = str | tuple[str, str]


@dataclass
class Start:
    """One start's flow task, and when it finished on the demo's clock (None while it runs)."""

    task: asyncio.Task[Outcome]
    finished: float | None = None

    def finish(self, at: float) -> None:
        self.finished = at


def start_fields(body: bytes) -> tuple[str | None, bool]:
    """The valid start id, if any, and whether the start form marks a retry."""
    fields = parse_qs(body.decode("utf-8", "replace"))
    candidate = fields.get("start_id", [""])[0]
    start_id = candidate if START_ID.fullmatch(candidate) else None
    return start_id, fields.get("retry") == ["1"]


class Demo:
    """The demo's state beside the gateway's: the controller, the starts and the cleanup."""

    gateway: Gateway

    def __init__(
        self,
        settings: DemoSettings,
        gateway_settings: GatewaySettings,
        index: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.allowed = gateway_settings.allowed_servers
        self.secure = gateway_settings.secure_cookies
        self.page = with_banner(index)
        self.start_page = string.Template(template("start.html"))
        ## the usage stats, None unless BWTIDY_STATS=1 (dev/demo.md, Usage stats)
        self.counters = stats.Counters(warm=self.warm_count)
        self.usage = (
            stats.UsageCache(gateway_settings.stats_path, settings.stats_demos)
            if gateway_settings.stats
            else None
        )
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        ## the monotonic start of every live demo, for the hard maximum
        self.started: dict[AccountKey, float] = {}
        ## what the browser of every handed-out demo reported with the stats on, handed to the
        ## counters at its end
        self.activity: dict[AccountKey, stats.Activity] = {}
        ## the live demos of uncounted browsers, whose requests the usage stats leave out
        self.uncounted: set[AccountKey] = set()
        ## the starts by their one-time start id, so a repeated post joins the same start
        self.starts: dict[str, Start] = {}
        ## the monotonic clock the start ids are forgotten by and activity reports are spaced by,
        ## patched in tests instead of sleeping
        self.clock: Callable[[], float] = time.monotonic
        ## the emails released or being released, so each user is released once
        self._released: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()
        ## the warm sessions ready to hand out, oldest first (dev/demo.md, Start flow)
        self.ready: list[Session] = []
        ## whether a session is being warmed, and the future of the one click that claimed it
        self.warming = False
        self._warming_worker: Worker | None = None
        self._claim: asyncio.Future[Session | None] | None = None
        ## set when a warm session may be missing: one was handed out or a demo ended
        self._wake = asyncio.Event()

    @contextlib.asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        """The controller's client, the start sweep and the hard maximum around the app."""
        async with httpx.AsyncClient(
            base_url=self.settings.controller_url,
            headers={"Authorization": f"Bearer {self.settings.controller_token}"},
            transport=self._transport,
            timeout=30.0,
        ) as client:
            self._client = client
            try:
                yield
            finally:
                for task in list(self._tasks):
                    task.cancel()
                await asyncio.gather(*self._tasks, return_exceptions=True)

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("The demo's controller client is not open")
        return self._client

    def background(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def watch_status(self) -> None:
        """Keep the controller's counts for the next capacity sample, until cancelled."""
        while True:
            try:
                response = await self.client.get("/status")
                found = (
                    stats.status_counts(response.json()) if response.status_code == 200 else None
                )
            except (httpx.HTTPError, ValueError):
                found = None
            self.counters.status = found
            await asyncio.sleep(stats.STATUS_EVERY)

    async def usage_section(self) -> tuple[str, str]:
        """The start page's head and Usage section, both empty with the stats off."""
        if self.usage is None:
            return "", ""
        try:
            return stats.head(), stats.render(await self.usage.get())
        except Exception as error:
            log.warning("The usage section failed: %s", type(error).__name__)
            return "", stats.render(None)

    async def take(self) -> Vault | None:
        """A ready vault from the controller, None when none is ready yet. It raises DemoFull
        when every vault is handed out (DEMO_MAX)."""
        response = await self.client.post("/take")
        if response.status_code == 409:
            return None
        if response.status_code == 503:
            raise DemoFull
        response.raise_for_status()
        data = response.json()
        return Vault(server=data["server"], email=data["email"], password=data["password"])

    async def release(self, email: str) -> None:
        """Have the controller delete the Vaultwarden user, once per email."""
        if email in self._released:
            return
        if not email.endswith("@" + DOMAIN):
            log.warning("Left the user %s alone, it is not a demo user", email)
            return
        self._released.add(email)
        wait = RELEASE_WAIT
        for attempt in range(1, RELEASE_TRIES + 1):
            try:
                response = await self.client.post("/release", json={"email": email})
            except httpx.TransportError as error:
                reason = type(error).__name__
            else:
                if response.status_code == 204:
                    log.info("Released the demo user %s", email)
                    return
                if response.status_code != 502:
                    log.error(
                        "The controller refused to release %s: %d", email, response.status_code
                    )
                    self._released.discard(email)
                    return
                reason = "Vaultwarden refused the deletion"
            if attempt < RELEASE_TRIES:
                log.warning("Releasing %s failed (%s), trying again in %g s", email, reason, wait)
                await asyncio.sleep(wait)
                wait *= 2
        log.error("Releasing %s failed %d times, the user stays", email, RELEASE_TRIES)
        self._released.discard(email)

    def delete_account(self, host_dir: str, email: str) -> None:
        """Delete the account directory with its backups, the way Gateway.delete_on_request
        does. The caller holds the account's lock and knows no worker runs in it."""
        accounts = self.gateway.accounts
        path = accounts.root / host_dir / email
        try:
            if path.is_symlink() or path.exists():
                accounts.delete(path, force=True)
                log.info("Deleted the demo account %s/%s", host_dir, email)
            elif accounts.backups is not None:
                accounts.backups.remove(host_dir, email, force=True)
        except (AccountError, OSError) as error:
            log.error("Deleting the demo account %s/%s failed: %s", host_dir, email, error)

    async def end_account(self, key: AccountKey) -> None:
        """The cleanup of a demo: its account directory, its routing cookies and its user.

        Idempotent: once the directory is gone and the user released, it does nothing.
        """
        self.started.pop(key, None)
        activity = self.activity.pop(key, None)
        if activity is not None:
            self.counters.ended(activity)
        gateway = self.gateway
        async with gateway.lock(key):
            if gateway.workers.at(key.path(gateway.accounts.root)) is not None:
                log.warning("A worker runs in the demo account %s again, it stays", key.label)
                return
            self.delete_account(key.host_dir, key.email)
            gateway.forget_key(key)
        self.uncounted.discard(key)
        await self.release(key.email)

    async def cleanup(self, worker: Worker) -> None:
        """The gateway's on_worker_exit hook."""
        for session in [s for s in self.ready if s.worker is worker]:
            self.ready.remove(session)
            if session.keeper is not None:
                session.keeper.cancel()
            log.warning("The worker of a warm demo session exited")
        await self.end_account(worker.key)
        ## Stopping a failed login must not wake its own retry.
        if worker is not self._warming_worker:
            self._wake.set()

    async def end(self, token: str | None) -> None:
        """End the demo of this routing cookie: stop its worker, whose exit hook cleans up."""
        gateway = self.gateway
        key = gateway.route(token)
        gateway.forget(token)
        if key is None:
            return
        worker = gateway.workers.get(key)
        if worker is not None:
            log.info("Ending the demo %s", key.email)
            await gateway.workers.stop(worker)
        await self.end_account(key)

    async def abandon(self, email: str, key: AccountKey | None, worker: Worker | None) -> None:
        """Leave nothing of a start that failed: no worker, no directory, no user."""
        if worker is not None:
            await self.gateway.workers.stop(worker)
        if key is not None:
            await self.end_account(key)
        else:
            await self.release(email)

    async def prepare(self, *, warming: bool = False) -> Session:
        """Take a ready vault and log its worker in server side (dev/demo.md, Start flow), the
        one copy of the steps a click and the warming share.

        It raises DemoFull or NoVault for the controller's answer, LimitError for a cap of the
        gateway and StartFailed for any other failure. A failure leaves nothing behind.
        """
        what = "Warming a demo session" if warming else "The demo start"
        try:
            vault = await self.take()
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            log.error("The controller handed out no vault: %s", type(error).__name__)
            raise StartFailed from None
        if vault is None:
            raise NoVault
        key: AccountKey | None = None
        worker: Worker | None = None
        try:
            if normalize_server(vault.server)[0] != self.settings.server:
                raise AccountError("The vault is not on the demo's server.")
            key = await account_key(vault.server, vault.email, self.allowed)
            worker = await self.gateway.open(key, create=True)
            if worker is None:
                raise WorkerStartError("The worker did not start.")
            if warming:
                self._warming_worker = worker
            cookie = await log_in(worker, vault)
        except LimitError:
            log.info("%s for %s reached a cap", what, vault.email)
            await self.abandon(vault.email, key, worker)
            raise
        except Exception as error:
            ## the step of a failed login, else the type only: no answer of the worker is logged
            reason = str(error) if isinstance(error, LoginFailed) else type(error).__name__
            log.error("%s for %s failed: %s", what, vault.email, reason)
            await self.abandon(vault.email, key, worker)
            raise StartFailed from None
        except BaseException:
            await self.abandon(vault.email, key, worker)
            raise
        return Session(key, worker, cookie)

    def hand_out(
        self, session: Session, began: float, counted: bool, retry: bool, warm: bool = False
    ) -> Outcome:
        """The session's routing cookie: from here on a browser reaches its worker. An uncounted
        session leaves nothing in the usage stats. warm is a session that was kept ready."""
        token = self.gateway.issue(session.key, None)
        self.started[session.key] = time.monotonic()
        if not counted:
            self.uncounted.add(session.key)
        elif self.usage is not None:
            self.activity[session.key] = stats.Activity()
        log.info("Started the demo %s", session.key.email)
        if counted:
            self.counters.started(time.monotonic() - began)
            if retry:
                self.counters.got_in_after_waiting()
            if warm:
                self.counters.warm_started()
        self._wake.set()
        return token, session.cookie

    def take_ready(self) -> Session | None:
        """The oldest warm session whose worker still runs, taken off the list."""
        while self.ready:
            session = self.ready.pop(0)
            if session.keeper is not None:
                session.keeper.cancel()
            if self.gateway.workers.get(session.key) is session.worker:
                return session
        return None

    async def claim_warming(self) -> Session | None:
        """The session being warmed for this click alone, None when there is none to claim or
        its warming failed."""
        if not self.warming or self._claim is not None:
            return None
        claim: asyncio.Future[Session | None] = asyncio.get_running_loop().create_future()
        self._claim = claim
        try:
            return await claim
        except asyncio.CancelledError:
            ## a click gone after the hand over: the session goes back to the warm ones
            if claim.done() and not claim.cancelled() and (session := claim.result()):
                self.keep(session)
            raise

    async def _start_flow(self, old_token: str | None, counted: bool, retry: bool) -> Outcome:
        """One start of a demo (dev/demo.md, Start flow): end the demo of the browser's routing
        cookie, then hand out a warm session, else take a ready vault and log its worker in."""
        await self.end(old_token)
        began = time.monotonic()
        session = self.take_ready() or await self.claim_warming()
        if session is not None:
            return self.hand_out(session, began, counted, retry, warm=True)
        count_refusal = counted and not retry
        try:
            session = await self.prepare()
        except DemoFull:
            log.info("A demo start found every demo vault handed out")
            if count_refusal:
                self.counters.refused(full=True)
            return "full"
        except NoVault:
            log.info("A demo start found no ready vault")
            if count_refusal:
                self.counters.refused(full=False)
            return "free"
        except LimitError:
            if count_refusal:
                self.counters.refused(full=True)
            return "full"
        except StartFailed:
            return "failed"
        return self.hand_out(session, began, counted, retry)

    def warm_count(self) -> int:
        """The warm sessions, ready or being warmed for no click, for the capacity sample."""
        return len(self.ready) + (1 if self.warming and self._claim is None else 0)

    def keep(self, session: Session) -> None:
        """Add a session to the warm ones and keep it alive."""
        self.ready.append(session)
        session.keeper = asyncio.create_task(self.keep_alive(session))
        self._tasks.add(session.keeper)
        session.keeper.add_done_callback(self._tasks.discard)

    async def keep_alive(self, session: Session) -> None:
        """Keep a warm session's worker alive the way an open tab does, until it is handed out.

        A heartbeat every warm_heartbeat and GET /api/session (which counts as activity) every
        warm_activity. A failed call ends the session's worker, whose exit hook cleans up.
        """
        loop = asyncio.get_running_loop()
        cookie = [("cookie", f"{SESSION_COOKIE}={session.cookie}")]
        active = loop.time()
        while True:
            await asyncio.sleep(self.settings.warm_heartbeat)
            calls = [("POST", "/api/session/heartbeat")]
            if loop.time() - active >= self.settings.warm_activity:
                calls.append(("GET", "/api/session"))
                active = loop.time()
            for method, url in calls:
                try:
                    status = (
                        (await call(session.worker, method, url, cookie))[0]
                        if session.worker.running
                        else 0
                    )
                except Exception as error:
                    log.warning(
                        "A warm session's %s %s failed: %s", method, url, type(error).__name__
                    )
                    status = 0
                if session not in self.ready:
                    return
                if not 200 <= status < 300:
                    log.warning(
                        "A warm session's %s %s answered %d, ending it", method, url, status
                    )
                    self.ready.remove(session)
                    await self.gateway.workers.stop(session.worker)
                    self._wake.set()
                    return

    async def warm_one(self) -> bool:
        """Warm one session, for the click that claims it or else for the warm ones. False when
        it failed or no worker slot was free."""
        gateway = self.gateway
        if gateway.workers.count() >= gateway.settings.max_workers:
            return False
        self.warming = True
        self._claim = None
        session: Session | None = None
        try:
            session = await self.prepare(warming=True)
        except (DemoFull, NoVault, LimitError, StartFailed):
            pass
        finally:
            self.warming = False
            self._warming_worker = None
            claim, self._claim = self._claim, None
            if claim is not None and not claim.done():
                claim.set_result(session)
            elif session is not None:
                log.info("A demo session is warm")
                self.keep(session)
        return session is not None

    async def keep_warm(self) -> None:
        """Keep settings.warm sessions ready, one warmed at a time, until cancelled.

        A timeout doubles the delay up to WARM_RETRY_MAX. Handing out a session or ending a
        demo interrupts the wait and resets the delay to WARM_RETRY.
        """
        retry = WARM_RETRY
        while True:
            self._wake.clear()
            if len(self.ready) >= self.settings.warm:
                await self._wake.wait()
                continue
            if await self.warm_one():
                retry = WARM_RETRY
                continue
            try:
                await asyncio.wait_for(self._wake.wait(), retry)
            except TimeoutError:
                retry = min(retry * 2, WARM_RETRY_MAX)
            else:
                retry = WARM_RETRY

    def _answer(self, outcome: Outcome) -> Response:
        """The answer every post of one start gets: the 303 of the note, or 303 to / with both
        cookies set exactly as a start sets them."""
        if isinstance(outcome, str):
            return noted(outcome)
        token, session = outcome
        response = RedirectResponse("/", status_code=303)
        for name, value in ((ACCOUNT_COOKIE, token), (SESSION_COOKIE, session)):
            response.set_cookie(
                name, value, httponly=True, samesite="strict", path="/", secure=self.secure
            )
        return response

    def _prune_starts(self, now: float) -> None:
        """Forget the starts finished START_FORGET ago, then the oldest finished ones, so one
        more start never crowds the table past START_IDS_MAX."""
        expired = [
            start_id
            for start_id, start in self.starts.items()
            if start.finished is not None and now - start.finished >= START_FORGET
        ]
        for start_id in expired:
            del self.starts[start_id]
        finished = [
            start_id for start_id, start in self.starts.items() if start.finished is not None
        ]
        for start_id in finished[: max(0, len(self.starts) - START_IDS_MAX + 1)]:
            del self.starts[start_id]

    def _track(self, start_id: str, old_token: str | None, counted: bool, retry: bool) -> Start:
        """Run one start flow for this id in its own task and keep it by the id."""
        task = asyncio.create_task(self._start_flow(old_token, counted, retry))
        start = Start(task)
        task.add_done_callback(lambda _task: start.finish(self.clock()))
        self.starts[start_id] = start
        return start

    async def start(self, request: Request) -> Response:
        if request.headers.get("sec-fetch-site", "none") not in SAME_SITE:
            return PlainTextResponse(CROSS_SITE, 403)
        if self.gateway.needs_consent(request):
            return PlainTextResponse(CONSENT_REQUIRED, 403)
        try:
            body = await read_body(request.receive, START_BODY_LIMIT)
        except Disconnected:
            ## the browser is gone: nothing to answer and no start to run or join
            return Response(status_code=499)
        except BodyTooLarge:
            return PlainTextResponse(TOO_LARGE, 413)
        start_id, retry = start_fields(body)
        counted = not self.uncounted_browser(request)
        if start_id is None:
            ## a page rendered before the start id: a start of its own, as before
            outcome = await self._start_flow(request.cookies.get(ACCOUNT_COOKIE), counted, retry)
            return self._answer(outcome)
        self._prune_starts(self.clock())
        start = self.starts.get(start_id)
        if start is None:
            if len(self.starts) >= START_IDS_MAX:
                log.info("A demo start found %d starts still running", len(self.starts))
                return noted("failed")
            start = self._track(start_id, request.cookies.get(ACCOUNT_COOKIE), counted, retry)
        ## shielded, so a browser that drops its first post does not cancel the start
        outcome = await asyncio.shield(start.task)
        return self._answer(outcome)

    def uncounted_browser(self, request: Request) -> bool:
        """Whether the browser's cookie holds DEMO_UNCOUNTED_KEY, which leaves it out of the
        usage stats (dev/demo.md, Usage stats)."""
        key = self.settings.uncounted_key
        value = request.cookies.get(UNCOUNTED_COOKIE)
        if not key or value is None:
            return False
        return hmac.compare_digest(value.encode(), key.encode())

    def uncounted_answer(self, request: Request) -> Response:
        """The answer to /demo?uncounted=KEY: 303 to the start page, with the cookie only for
        the right key, so the answer tells no guess apart and the key leaves the address bar."""
        response = RedirectResponse(START_PAGE, status_code=303)
        key = self.settings.uncounted_key
        given = request.query_params.get("uncounted", "")
        if hmac.compare_digest(given.encode(), key.encode()):
            response.set_cookie(
                UNCOUNTED_COOKIE,
                key,
                max_age=CONSENT_MAX_AGE,
                path=START_PAGE,
                httponly=True,
                samesite="strict",
                secure=self.secure,
            )
        return response

    def stats_label(self, key: AccountKey) -> str | None:
        """The label of a demo account's events, None for an uncounted demo's."""
        return None if key in self.uncounted else stats.vault_id(key)

    async def end_request(self, request: Request, response: Response) -> Response:
        if self.gateway.needs_consent(request):
            return PlainTextResponse(CONSENT_REQUIRED, 403)
        await self.end(request.cookies.get(ACCOUNT_COOKIE))
        for name in (ACCOUNT_COOKIE, SESSION_COOKIE):
            response.delete_cookie(
                name, httponly=True, samesite="strict", path="/", secure=self.secure
            )
        return response

    def activity_report(self, request: Request, kind: str) -> Response:
        """What activity.js reports of a live demo. Anything else records nothing, and only a
        cross-site request gets an error, so the script stays quiet once its demo ended."""
        if request.headers.get("sec-fetch-site", "none") not in SAME_SITE:
            return PlainTextResponse(CROSS_SITE, 403)
        key = self.gateway.route(request.cookies.get(ACCOUNT_COOKIE))
        activity = self.activity.get(key) if key is not None and key in self.started else None
        if activity is not None:
            activity.report(kind, self.clock())
        return Response(status_code=204)

    async def stop_expired(self) -> None:
        """Stop every demo older than DEMO_SESSION_MAX. Its exit hook cleans up."""
        now = time.monotonic()
        for key, started in list(self.started.items()):
            if now - started < self.settings.session_max:
                continue
            self.started.pop(key, None)
            log.info("The demo %s reached its maximum time, ending it", key.email)
            worker = self.gateway.workers.get(key)
            if worker is None:
                self.background(self.end_account(key))
            else:
                self.background(self.gateway.workers.stop(worker))

    async def enforce_max(self) -> None:
        while True:
            await asyncio.sleep(self.settings.max_poll)
            await self.stop_expired()

    async def sweep(self) -> None:
        """Delete every account left from before and release its user: all are demo accounts."""
        accounts = self.gateway.accounts
        found: list[tuple[str, str]] = []
        for path in accounts.temporary_directories():
            accounts.delete_temporary(path)
            found.append((path.parent.name, path.name.removeprefix(TEMPORARY_PREFIX)))
        found += [(path.parent.name, path.name) for path in accounts.account_directories()]
        if accounts.backups is not None and accounts.backups.root.is_dir():
            for host in sorted(accounts.backups.root.iterdir()):
                if host.is_dir() and not host.is_symlink():
                    found += [(host.name, path.name) for path in sorted(host.iterdir())]
        for host_dir, email in dict.fromkeys(found):
            self.delete_account(host_dir, email)
        if found:
            log.info("Deleted %d demo accounts left from before", len(dict.fromkeys(found)))
        for email in dict.fromkeys(email for _, email in found):
            await self.release(email)

    def docs_note(self, path: str, host: str) -> str:
        """The note for a docs page, with the MCP address on the MCP tutorial."""
        mcp = ""
        if path in MCP_PAGES:
            name = (self.settings.public_host if self.secure else "") or host
            address = f"{'https' if self.secure else 'http'}://{name}/mcp"
            mcp = string.Template(template("docs_mcp.html")).substitute(
                address=html.escape(address), days=MCP_TOKEN_DAYS
            )
        return string.Template(template("docs_note.html")).substitute(
            idle=duration(self.settings.idle_timeout),
            total=duration(self.settings.session_max),
            mcp=mcp,
        )

    def router(self) -> APIRouter:
        router = APIRouter()

        @router.get(START_PAGE, include_in_schema=False)
        async def start_page(request: Request, note: str | None = None) -> Response:
            if self.settings.uncounted_key and "uncounted" in request.query_params:
                return self.uncounted_answer(request)
            text = NOTES.get(note or "")
            if not self.gateway.needs_consent(request):
                action = string.Template(template("start_button.html")).substitute(
                    start_id=secrets.token_urlsafe(24)
                )
            elif note == "declined":
                action = template("consent_declined.html")
            else:
                action = template("consent_form.html")
            head, usage = await self.usage_section()
            page = HTMLResponse(
                self.start_page.substitute(
                    note=f'<p class="note" role="status">{text}</p>' if text else "",
                    idle=duration(self.settings.idle_timeout),
                    total=duration(self.settings.session_max),
                    head=head,
                    usage=usage,
                    action=action,
                ),
                headers={"Cache-Control": "no-store"},
            )
            if self.gateway.recorder is not None and not self.uncounted_browser(request):
                self.gateway.recorder.demo_view()
            return page

        @router.get(STATS_PATH, include_in_schema=False)
        async def usage() -> Response:
            if self.usage is None:
                return PlainTextResponse("The demo keeps no usage stats.", 404)
            found = await self.usage.get()
            if found is None:
                return PlainTextResponse(stats.UNAVAILABLE, 503)
            return JSONResponse(found, headers={"Cache-Control": "public, max-age=60"})

        @router.get(STATIC_PATH + "/{name:path}", include_in_schema=False)
        def static(name: str) -> Response:
            kind = STATIC.get(name)
            if kind is None:
                return PlainTextResponse("Not found", 404)
            data = resources.files("bwtidy_demo").joinpath("static", *name.split("/")).read_bytes()
            return Response(
                data, media_type=kind, headers={"Cache-Control": "public, max-age=3600"}
            )

        @router.post(CONSENT_PATH, include_in_schema=False)
        def consent(request: Request) -> Response:
            if request.headers.get("sec-fetch-site", "none") not in SAME_SITE:
                return PlainTextResponse(CROSS_SITE, 403)
            response = RedirectResponse(START_PAGE, status_code=303)
            if self.gateway.needs_consent(request):
                response.set_cookie(
                    CONSENT_COOKIE,
                    CONSENT_ACCEPTED,
                    max_age=CONSENT_MAX_AGE,
                    samesite="lax",
                    secure=self.secure,
                )
            return response

        @router.post(START_PATH, include_in_schema=False)
        async def start(request: Request) -> Response:
            return await self.start(request)

        @router.post(END_PATH, include_in_schema=False)
        async def end(request: Request) -> Response:
            return await self.end_request(request, RedirectResponse(START_PAGE, status_code=303))

        @router.post(ACTIVITY_PATH, include_in_schema=False)
        def activity(request: Request, kind: str = "") -> Response:
            return self.activity_report(request, kind)

        @router.get("/", include_in_schema=False)
        @router.get("/index.html", include_in_schema=False)
        def index(request: Request) -> Response:
            if (
                self.gateway.needs_consent(request)
                or self.gateway.route(request.cookies.get(ACCOUNT_COOKIE)) is None
            ):
                return RedirectResponse(START_PAGE, status_code=303)
            return HTMLResponse(self.page, headers={"Cache-Control": "no-store"})

        return router


def noted(note: str) -> Response:
    return RedirectResponse(f"{START_PAGE}?note={note}", status_code=303)


class DemoMiddleware:
    """Runs before the gateway's proxy: the refused routes, End demo and the MCP token cap."""

    def __init__(self, app: ASGIApp, demo: Demo) -> None:
        self.app = app
        self.demo = demo

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method = scope["method"]
        path = canonical(scope["path"])
        if refused(method, path):
            ## repr: the path comes from the request and may hold a line break
            log.info("Refused %s %r", method, path[:200])
            await PlainTextResponse(REFUSED, 403)(scope, receive, send)
        elif method == "DELETE" and path == ACCOUNT_PATH:
            response = await self.demo.end_request(Request(scope), Response(status_code=204))
            await response(scope, receive, send)
        elif method == "POST" and path == MCP_TOKEN_PATH:
            try:
                body = await read_body(receive, TOKEN_BODY_LIMIT)
            except Disconnected:
                return
            except BodyTooLarge:
                await PlainTextResponse(TOO_LARGE, 413)(scope, receive, send)
                return
            scope, receive = with_body(scope, receive, capped_days(body))
            await self.app(scope, receive, send)
        elif method == "GET" and (path == DOCS_PATH or path.startswith(DOCS_PATH + "/")):
            await self.docs(scope, receive, send, path)
        else:
            await self.app(scope, receive, send)

    async def docs(self, scope: Scope, receive: Receive, send: Send, path: str) -> None:
        """A docs page answered by the site, with the demo's note added to its HTML."""
        ## a conditional request would get a 304 for the page without the note
        scope = {
            **scope,
            "headers": [
                (name, value)
                for name, value in scope["headers"]
                if name not in (b"if-none-match", b"if-modified-since", b"range")
            ],
        }
        host = Request(scope).headers.get("host", "localhost")
        held: list[Message] = []
        page = False

        async def intercept(message: Message) -> None:
            nonlocal page
            if message["type"] == "http.response.start":
                headers = Headers(raw=message["headers"])
                page = message["status"] == 200 and headers.get("content-type", "").startswith(
                    "text/html"
                )
                if not page:
                    await send(message)
                    return
            elif not page:
                await send(message)
                return
            held.append(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                start = held[0]
                body = b"".join(m.get("body", b"") for m in held[1:])
                text = with_docs_note(
                    body.decode("utf-8", "replace"), self.demo.docs_note(path, host)
                ).encode()
                headers = MutableHeaders(raw=list(start["headers"]))
                for name in ("etag", "last-modified", "content-length"):
                    del headers[name]
                headers["content-length"] = str(len(text))
                headers["cache-control"] = "no-store"
                await send({**start, "headers": headers.raw})
                await send({"type": "http.response.body", "body": text})

        await self.app(scope, receive, intercept)


def create_demo_app(
    gateway_settings: GatewaySettings,
    settings: DemoSettings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """The gateway wrapped by the demo. transport replaces the controller's in tests."""
    demo = Demo(settings, gateway_settings, read_index(gateway_settings, settings), transport)
    app = create_gateway_app(
        gateway_settings,
        routers=[demo.router()],
        on_worker_exit=demo.cleanup,
        stats_account=demo.stats_label,
        stats_extra=demo.counters.extra,
    )
    demo.gateway = app.state.gateway
    app.state.demo = demo
    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with demo.running():
            await demo.sweep()
            async with inner(app):
                tasks = [asyncio.create_task(demo.enforce_max())]
                if settings.warm:
                    tasks.append(asyncio.create_task(demo.keep_warm()))
                if demo.usage is not None:
                    tasks.append(asyncio.create_task(demo.watch_status()))
                try:
                    yield
                finally:
                    for task in tasks:
                        task.cancel()
                    for task in tasks:
                        with contextlib.suppress(asyncio.CancelledError):
                            await task

    app.router.lifespan_context = lifespan
    ## added last, so it is the outermost and runs before the gateway's proxy
    app.add_middleware(DemoMiddleware, demo=demo)
    ## again around the demo's middleware, so the answers it gives itself carry the headers too
    app.add_middleware(SecurityHeadersMiddleware, docs_path=DOCS_PATH)
    return app


class RedactUncounted(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) != 5 or not isinstance(args[2], str):
            return True
        path, _, query = args[2].partition("?")
        if query:
            ## Decode only names so every other field keeps its original spelling.
            fields = query.split("&")
            for index, param in enumerate(fields):
                if unquote_plus(param.partition("=")[0]) == "uncounted":
                    fields[index] = "uncounted=REDACTED"
            record.args = (*args[:2], path + "?" + "&".join(fields), *args[3:])
        return True


def demo_log_config() -> dict[str, Any]:
    config = uvicorn_log_config()
    config["filters"] = {"uncounted": {"()": RedactUncounted}}
    config["loggers"]["uvicorn.access"]["filters"] = ["uncounted"]
    return config


def run() -> None:
    setup_logging()
    logging.getLogger("bwtidy_demo").setLevel(logging.INFO)
    try:
        gateway_settings = GatewaySettings.from_env()
        app = create_demo_app(gateway_settings, DemoSettings.from_env())
    except SettingsError as error:
        raise SystemExit(str(error)) from None
    uvicorn.run(
        app,
        host=gateway_settings.host,
        port=gateway_settings.port,
        log_config=demo_log_config(),
        timeout_graceful_shutdown=REQUEST_DRAIN,
    )
