import asyncio
import contextlib
import json
import logging
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Generator, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx2 as httpx
import pytest
from bwtidy.config import SettingsError
from bwtidy.gateway import workers as workers_module
from bwtidy.gateway.headers import APP_POLICY, DOCS_POLICY
from bwtidy.gateway.settings import GatewaySettings
from bwtidy.protocol import (
    ACCOUNT_COOKIE,
    CONSENT_ACCEPTED,
    CONSENT_COOKIE,
    SESSION_COOKIE,
)
from fastapi.testclient import TestClient

from bwtidy_demo import gateway as demo_gateway
from bwtidy_demo.gateway import NOTES, REFUSED, TOO_LARGE, DemoSettings, create_demo_app, read_index

SERVER = "https://vaultwarden"
TOKEN = "controller-token-1"
LOGIN_ID = "login-1"
## the fake worker's bw login fails for this password
WRONG = "wrong-password"
INDEX = """<!doctype html>
<html lang="en">
<head><title>bwtidy</title></head>
<body>
<div id="root"></div>
</body>
</html>
"""
DOCS_PAGE = """<!doctype html>
<html><body><main>
<article class="md-content__inner md-typeset"><h1>Tutorial</h1></article>
</main></body></html>
"""
## the fake worker: its health, the bw-login sequence of dev/demo.md (the output answers
## running once, then exits with 1 for WRONG and 0 for any other password), and an echo of every
## other request. Every request but the health polls is appended to the file seen.
FAKE_WORKER = f"""#!{sys.executable}
import json, os, signal, time
from http.server import BaseHTTPRequestHandler
from socketserver import UnixStreamServer

def terminate(*args):
    marker = os.environ.get("BWTIDY_TEST_SIGTERM_MARKER")
    if marker:
        with open(marker, "w"):
            pass
        release = os.environ["BWTIDY_TEST_SIGTERM_RELEASE"]
        while not os.path.exists(release):
            time.sleep(0.001)
    ## closing a response can replace SystemExit with BrokenPipeError during request cleanup
    os._exit(0)


signal.signal(signal.SIGTERM, terminate)
state = {{"password": None, "polls": 0}}


class Handler(BaseHTTPRequestHandler):
    wbufsize = -1

    def read(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length).decode()

    def handle_any(self):
        body = self.read() if self.command in ("POST", "PUT", "DELETE") else ""
        if self.path == "/api/health":
            return self.answer({{"status": "ok"}})
        with open("seen", "a") as file:
            file.write(json.dumps([self.command, self.path, body]) + "\\n")
        login = self.headers.get("X-Bwtidy-Login") == "{LOGIN_ID}"
        if self.command == "POST" and self.path == "/api/bw-login":
            state["password"] = json.loads(body)["password"]
            return self.answer({{"loginId": "{LOGIN_ID}"}})
        if self.path.startswith("/api/bw-login/output") and login:
            state["polls"] += 1
            if state["polls"] == 1:
                return self.answer({{"text": "Logging in", "next": 10, "running": True,
                                     "exitCode": None}})
            code = 1 if state["password"] == "{WRONG}" else 0
            return self.answer({{"text": "", "next": 10, "running": False, "exitCode": code}})
        if self.command == "POST" and self.path == "/api/bw-login/finish" and login:
            os.unlink(os.environ["BWTIDY_PENDING_MARKER"])
            cookie = "{SESSION_COOKIE}=session-" + str(os.getpid()) + "; HttpOnly; Path=/"
            return self.answer({{"state": "unlocked"}}, [("Set-Cookie", cookie)])
        self.answer({{"method": self.command, "path": self.path, "body": body,
                      "cookie": self.headers.get("Cookie")}})

    do_GET = do_POST = do_PUT = do_DELETE = handle_any

    def answer(self, data, extra=()):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)
        if self.path == "/test/buffered":
            with open(os.environ["BWTIDY_TEST_RESPONSE_MARKER"], "w"):
                pass
            while not os.path.exists(os.environ["BWTIDY_TEST_SIGTERM_RELEASE"]):
                time.sleep(0.001)

    def address_string(self):
        return "unix"

    def log_message(self, *args):
        pass


path = os.environ["BWTIDY_SOCKET"]
if os.path.exists(path):
    os.unlink(path)
UnixStreamServer(path, Handler).serve_forever()
"""


def email(word: str) -> str:
    return f"{word}-paper-cloud-river@demo.bwtidy.test"


class FakeController:
    """The controller's API: the vaults in ready are handed out in turn. The first
    fail_releases releases answer 502."""

    def __init__(self, ready: list[str] | None = None, full: bool = False) -> None:
        self.ready = list(ready if ready is not None else [email(w) for w in WORDS])
        self.full = full
        self.passwords: dict[str, str] = {}
        self.taken: list[str] = []
        self.release_calls: list[str] = []
        self.released: list[str] = []
        self.fail_releases = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if request.method == "POST" and request.url.path == "/take":
            if not self.ready:
                if self.full:
                    return httpx.Response(503, text="Every demo vault is handed out.")
                return httpx.Response(409, text="No demo vault is ready.")
            taken = self.ready.pop(0)
            self.taken.append(taken)
            password = self.passwords.get(taken, f"password-of-{taken.split('@')[0]}")
            return httpx.Response(
                200, json={"server": SERVER, "email": taken, "password": password}
            )
        if request.method == "POST" and request.url.path == "/release":
            released = json.loads(request.content)["email"]
            self.release_calls.append(released)
            if self.fail_releases:
                self.fail_releases -= 1
                return httpx.Response(502, text="Vaultwarden did not delete the user.")
            self.released.append(released)
            return httpx.Response(204)
        return httpx.Response(404)


WORDS = ["amber", "birch", "cedar", "dune", "elm"]


class Env:
    def __init__(self, client: TestClient, controller: FakeController, root: Path) -> None:
        self.client = client
        self.app: Any = client.app
        self.controller = controller
        self.root = root

    @property
    def demo(self):
        return self.app.state.demo

    @property
    def gateway(self):
        return self.app.state.gateway

    def request(
        self, method: str, path: str, cookies: dict[str, str] | None = None, **kwargs: Any
    ) -> httpx.Response:
        """A request with exactly these cookies: the client's jar never carries one over."""
        headers = dict(kwargs.pop("headers", {}))
        if cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        response = self.client.request(
            method, path, headers=headers, follow_redirects=False, **kwargs
        )
        self.client.cookies.clear()
        return response

    def start(self) -> dict[str, str]:
        """Start a demo, answer its two cookies."""
        response = self.request("POST", "/demo/start")
        assert response.status_code == 303, response.text
        assert response.headers["location"] == "/"
        return {
            ACCOUNT_COOKIE: response.cookies[ACCOUNT_COOKIE],
            SESSION_COOKIE: response.cookies[SESSION_COOKIE],
        }

    def directory(self, address: str) -> Path:
        return self.root / "a" / "vaultwarden" / address

    def seen(self, address: str) -> list[list[str]]:
        path = self.directory(address) / "seen"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def running(self) -> list[Any]:
        return [w for w in self.gateway.workers._workers.values() if w.running]

    def call(self, function, *args: Any) -> Any:
        """Run an async function of the app in its event loop."""
        assert self.client.portal is not None
        return self.client.portal.call(function, *args)


def wait_for(done, what: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while not done():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.02)


def set_cookies(response: httpx.Response) -> dict[str, str]:
    """Every Set-Cookie of the answer by its cookie's name, lowercased."""
    found = {}
    for header in response.headers.get_list("set-cookie"):
        found[header.split("=", 1)[0]] = header.lower()
    return found


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workers_module, "HEALTH_POLL", 0.01)
    monkeypatch.setattr(demo_gateway, "LOGIN_POLL", 0.01)
    monkeypatch.setattr(demo_gateway, "RELEASE_WAIT", 0.0)


def run_root(tmp_path: Path) -> Path:
    """The workers' sockets of the test whose tmp_path this is, in /tmp and never under
    tmp_path: TMPDIR can be deep, and a Unix socket path holds at most 107 bytes."""
    return Path("/tmp") / f"bwtidy-demo-run-{tmp_path.name}"


@pytest.fixture
def tmp_path() -> Iterator[Path]:
    path = Path(tempfile.mkdtemp(prefix="dg"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)
        shutil.rmtree(run_root(path), ignore_errors=True)


def gateway_settings(tmp_path: Path, **extra: Any) -> GatewaySettings:
    worker = tmp_path / "worker"
    worker.write_text(FAKE_WORKER)
    worker.chmod(0o755)
    static = tmp_path / "static"
    static.mkdir(exist_ok=True)
    (static / "index.html").write_text(INDEX)
    docs = tmp_path / "docs"
    (docs / "tutorial" / "mcp").mkdir(parents=True, exist_ok=True)
    (docs / "tutorial" / "first-cleanup").mkdir(parents=True, exist_ok=True)
    for name in ("tutorial/mcp", "tutorial/first-cleanup"):
        (docs / name / "index.html").write_text(DOCS_PAGE)
    (docs / "style.css").write_text("body { color: red }")
    options: dict[str, Any] = {
        "docs_dir": docs,
        "accounts_dir": tmp_path / "a",
        "allowed_servers": frozenset({SERVER}),
        "switch_uid": False,
        "cookie_notice": False,
        "worker_bin": worker,
        "start_timeout": 15.0,
        "static_dir": static,
        "run_dir": run_root(tmp_path),
        **extra,
    }
    return GatewaySettings(**options)


def demo_settings(**extra: Any) -> DemoSettings:
    """The demo's settings, with no warm session unless a test asks for them."""
    options: dict[str, Any] = {"warm": 0, **extra}
    return DemoSettings(controller_url="http://controller", controller_token=TOKEN, **options)


@contextlib.contextmanager
def open_env(
    tmp_path: Path,
    controller: FakeController | None = None,
    demo: dict[str, Any] | None = None,
    **extra: Any,
) -> Generator[Env]:
    controller = controller or FakeController()
    app = create_demo_app(
        gateway_settings(tmp_path, **extra),
        demo_settings(**(demo or {})),
        transport=httpx.MockTransport(controller.handle),
    )
    with TestClient(app) as client:
        yield Env(client, controller, tmp_path)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    with open_env(tmp_path) as opened:
        yield opened


def raw(env: Env, method: str, raw_path: str, cookies: dict[str, str], body: bytes = b"{}"):
    """A request with this raw path as it is: an HTTP client would resolve its dot segments."""

    async def run() -> tuple[int, bytes]:
        path, _, query = raw_path.partition("?")
        cookie = "; ".join(f"{k}={v}" for k, v in cookies.items())
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": unquote(path),
            "raw_path": path.encode(),
            "query_string": query.encode(),
            "root_path": "",
            "headers": [
                (b"host", b"testserver"),
                (b"cookie", cookie.encode()),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
        }
        sent = False
        messages: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.sleep(3600)
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            messages.append(message)

        await env.app(scope, receive, send)
        status = next(m["status"] for m in messages if m["type"] == "http.response.start")
        bodies = [m.get("body", b"") for m in messages if m["type"] == "http.response.body"]
        return status, b"".join(bodies)

    return env.call(run)


## every route of dev/demo.md, Refused routes, and the bw-login routes the browser never needs
REFUSED_ROUTES = [
    ("POST", "/gateway/account"),
    ("POST", "/api/bw-login"),
    ("POST", "/api/bw-login/input"),
    ("POST", "/api/bw-login/finish"),
    ("GET", "/api/bw-login/output"),
    ("DELETE", "/api/bw-login"),
    ("POST", "/api/session"),
    ("POST", "/api/bw-logout"),
    ("POST", "/api/account/delete"),
    ("POST", "/api/backups/earlier-password"),
    ("POST", "/api/backups/earlier-password/skip"),
]
## the same routes in the spellings that reach a worker's route all the same
REFUSED_SPELLINGS = [
    ("POST", "/api/./bw-login"),
    ("POST", "/api/x/../bw-login"),
    ("POST", "/api//bw-login"),
    ("POST", "/api/bw-login/"),
    ("POST", "/api/bw%2Dlogin"),
    ("POST", "/api/bw-login%2Ffinish"),
    ("POST", "/api/./session"),
    ("POST", "/api/session/"),
    ("POST", "/api/backups/./earlier-password"),
    ("POST", "/api/backups/earlier-password/"),
    ("POST", "/api/backups/earlier-password/x/../skip"),
    ("POST", "/api/./bw-logout"),
    ("POST", "/api/account/./delete"),
    ("POST", "/gateway/./account"),
    ("POST", "/gateway/account/"),
]
LOGIN_SEQUENCE = [
    ["POST", "/api/bw-login"],
    ["GET", "/api/bw-login/output?after=0"],
    ["GET", "/api/bw-login/output?after=10"],
    ["POST", "/api/bw-login/finish"],
]


def test_every_refused_route_answers_403_and_never_reaches_the_worker(env: Env):
    cookies = env.start()
    address = env.controller.taken[0]
    before = env.seen(address)
    body = {"server": SERVER, "email": "someone@example.test", "password": "a real one"}
    for method, path in REFUSED_ROUTES:
        response = env.request(method, path, cookies, json=body)
        assert response.status_code == 403, (method, path)
        assert response.text == REFUSED
    for method, path in REFUSED_SPELLINGS:
        status, content = raw(env, method, path, cookies, json.dumps(body).encode())
        assert status == 403, (method, path)
        assert content.decode() == REFUSED
    assert env.seen(address) == before


def test_the_routes_the_app_needs_still_reach_the_worker(env: Env):
    cookies = env.start()
    address = env.controller.taken[0]
    for method, path in [
        ("GET", "/api/session"),
        ("POST", "/api/session/heartbeat"),
        ("DELETE", "/api/session"),
        ("POST", "/api/account/delete-data"),
    ]:
        response = env.request(method, path, cookies)
        assert response.status_code == 200, (method, path)
        assert response.json()["path"] == path
    assert [line[:2] for line in env.seen(address)][len(LOGIN_SEQUENCE) :] == [
        ["GET", "/api/session"],
        ["POST", "/api/session/heartbeat"],
        ["DELETE", "/api/session"],
        ["POST", "/api/account/delete-data"],
    ]


@pytest.mark.parametrize("path", ["/", "/index.html"])
def test_the_app_without_a_live_demo_goes_to_the_start_page(env: Env, path: str):
    for cookies in [None, {ACCOUNT_COOKIE: "an-old-one"}]:
        response = env.request("GET", path, cookies)
        assert response.status_code == 303
        assert response.headers["location"] == "/demo"


def test_the_start_page_and_the_index_ask_robots_to_stay_away(env: Env):
    meta = '<meta name="robots" content="noindex, nofollow" />'
    assert meta in env.request("GET", "/demo").text
    page = env.request("GET", "/", env.start()).text
    assert page.index("<head>") < page.index(meta) < page.index("</head>")


def assert_browser_headers(response: httpx.Response, policy: str = APP_POLICY) -> None:
    ## get_list: a header set by both layers would be two entries
    assert response.headers.get_list("content-security-policy") == [policy]
    assert response.headers.get_list("x-frame-options") == ["DENY"]
    assert response.headers.get_list("x-content-type-options") == ["nosniff"]


def test_every_answer_of_the_demo_forbids_framing_and_carries_the_policy(env: Env):
    cookies = env.start()
    for method, path, status in [
        ("GET", "/demo", 200),
        ("GET", "/demo?note=full", 200),
        ("GET", "/", 303),
        ("GET", "/demo/static/usage.js", 200),
        ("GET", "/demo/static/nope.js", 404),
        ("POST", "/demo/consent", 303),
        ("GET", "/api/health", 200),
        ("GET", "/no-such-page", 404),
    ]:
        response = env.request(method, path)
        assert response.status_code == status, path
        assert_browser_headers(response)
    ## the frontend with the banner, and a proxied answer of the worker
    page = env.request("GET", "/", cookies)
    assert "End demo" in page.text
    assert_browser_headers(page)
    assert_browser_headers(env.request("GET", "/api/session", cookies))


def test_what_the_demos_own_middleware_answers_carries_them_too(env: Env):
    refused = env.request("POST", "/api/bw-login", json={})
    assert refused.status_code == 403
    assert refused.text == REFUSED
    assert_browser_headers(refused)
    ended = env.request("DELETE", "/gateway/account", env.start())
    assert ended.status_code == 204
    assert_browser_headers(ended)


def test_a_docs_page_with_the_note_carries_the_docs_policy(env: Env):
    page = env.request("GET", "/docs/tutorial/mcp/")
    assert "data-demo-note" in page.text
    assert_browser_headers(page, DOCS_POLICY)
    assert_browser_headers(env.request("GET", "/docs/style.css"), DOCS_POLICY)


def test_the_pages_of_the_demo_hold_no_inline_script(env: Env):
    """The policy runs no inline script, so one in a page would silently do nothing."""
    inline = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>|\son[a-z]+\s*=", re.IGNORECASE)
    pages = [
        env.request("GET", "/demo").text,
        env.request("GET", "/demo?note=full").text,
        env.request("GET", "/demo?note=declined").text,
        env.request("GET", "/", env.start()).text,
    ]
    for page in pages:
        assert inline.search(page) is None, inline.search(page)


START_SCRIPT = '<script src="/demo/static/start.js" defer></script>'


def test_the_start_page_loads_the_start_script_with_and_without_stats(tmp_path: Path):
    with open_env(tmp_path) as env:
        page = env.request("GET", "/demo").text
        assert START_SCRIPT in page
        assert '<p id="start-status" role="status"></p>' in page
        assert "button:disabled::after" in page
        assert "@media (prefers-reduced-motion: reduce)" in page
        assert "animation: none" in page
        assert "Stop trying" not in page
    with open_env(tmp_path, stats=True) as env:
        page = env.request("GET", "/demo?note=full").text
        assert START_SCRIPT in page
        assert "/demo/static/usage.js" in page


def css_rule(page: str, selector: str) -> str:
    """The body of the first style rule whose selector list is exactly selector."""
    match = re.search(r"\n\s*" + re.escape(selector) + r" \{([^{}]*)\}", page)
    assert match, selector
    return match.group(1)


def test_only_the_start_button_is_larger_and_pulses_now_and_then(env: Env):
    page = env.request("GET", "/demo").text
    rule = css_rule(page, ".start-button")
    assert "font-size: 1.15rem" in rule
    assert "padding: 0.9rem 2.2rem" in rule
    assert "animation: start-pulse 8s ease-out -3.2s infinite" in rule
    assert page.count("start-pulse") == 2
    states = [".start-button:hover", ".start-button:focus-visible", ".start-button:disabled"]
    off = css_rule(page, ",\n      ".join(states))
    assert "animation: none" in off
    keyframes = page.split("@keyframes start-pulse {", 1)[1].split("\n      }\n", 1)[0]
    assert "0%,\n        85% {" in keyframes
    assert "color-mix(in srgb, var(--accent) 55%, transparent)" in keyframes
    assert "90% {\n          transform: scale(1.04);" in keyframes
    assert "0 0 0 14px color-mix(in srgb, var(--accent) 0%, transparent)" in keyframes
    reduced = page.split("@media (prefers-reduced-motion: reduce) {", 1)[1]
    assert "button:disabled::after,\n        .start-button {\n          animation: none;" in reduced
    assert "<script" not in page.split("<style>", 1)[1].split("</style>", 1)[0]


def test_the_start_script_shows_progress_and_retries_only_busy_starts_in_this_tab(env: Env):
    response = env.request("GET", "/demo/static/start.js")
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/javascript; charset=utf-8"
    script = response.text
    assert "Starting your demo" in script
    assert "This takes about half a minute. Keep this tab open." in script
    assert "The demo tries again in " in script
    assert "Try again in a few minutes." in script
    assert "Stop trying" in script
    assert "var RETRY_SECONDS = 20;" in script
    assert "var LIMIT_MS = 15 * 60 * 1000;" in script
    assert re.findall(r"\?note=(\w+)", script) == ["full", "free"]
    assert "sessionStorage.setItem" in script
    assert "sessionStorage.getItem" in script
    assert "sessionStorage.removeItem" in script
    assert "cookie" not in script.lower()
    assert "document.visibilityState" in script
    assert "button.disabled = true" in script
    assert "button.click()" in script
    assert "preventDefault" not in script


## the one field the start page's form carries: the one-time start id of dev/demo.md, Start flow
START_ID_FIELD = re.compile(
    r'<input type="hidden" name="start_id" value="([A-Za-z0-9_-]{16,64})" />'
)


def test_the_start_page_has_one_button_and_one_hidden_start_id(env: Env):
    response = env.request("GET", "/demo")
    assert response.status_code == 200
    page = response.text
    assert '<form method="post" action="/demo/start">' in page
    assert "Start demo" in page
    [start_id] = START_ID_FIELD.findall(page)
    assert page.count("<input") == 1
    assert page.count("<button") == 1
    assert '<button type="submit" class="start-button">Start demo</button>' in page
    [other] = START_ID_FIELD.findall(env.request("GET", "/demo").text)
    assert other != start_id
    assert "deleted when the session ends" in page
    assert "Never enter your own details" in page
    assert "after 45 minutes at most" in page
    assert all(note not in page for note in NOTES.values())


def test_two_posts_with_the_same_id_at_once_take_one_vault(env: Env):
    start_id = "at-once-" + "x" * 24
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(
                lambda _: env.request("POST", "/demo/start", data={"start_id": start_id}),
                range(2),
            )
        )
    assert len(env.controller.taken) == 1
    for response in responses:
        assert response.status_code == 303
        assert response.headers["location"] == "/"
        assert set(response.cookies) == {ACCOUNT_COOKIE, SESSION_COOKIE}
    assert responses[0].cookies[ACCOUNT_COOKIE] == responses[1].cookies[ACCOUNT_COOKIE]
    assert responses[0].cookies[SESSION_COOKIE] == responses[1].cookies[SESSION_COOKIE]
    assert env.demo.counters.extra()["sessions"] == 1


def test_a_post_with_the_same_id_after_the_start_gets_the_same_answer(env: Env):
    start_id = "finished-" + "y" * 24
    first = env.request("POST", "/demo/start", data={"start_id": start_id})
    assert first.status_code == 303
    second = env.request("POST", "/demo/start", data={"start_id": start_id, "retry": "1"})
    assert second.status_code == 303
    assert second.headers["location"] == "/"
    assert second.cookies[ACCOUNT_COOKIE] == first.cookies[ACCOUNT_COOKIE]
    assert second.cookies[SESSION_COOKIE] == first.cookies[SESSION_COOKIE]
    assert len(env.controller.taken) == 1
    address = env.controller.taken[0]
    assert env.directory(address).exists()
    assert env.controller.released == []
    cookies = {
        ACCOUNT_COOKIE: first.cookies[ACCOUNT_COOKIE],
        SESSION_COOKIE: first.cookies[SESSION_COOKIE],
    }
    assert env.request("GET", "/", cookies).status_code == 200
    extra = env.demo.counters.extra()
    assert extra["sessions"] == 1
    assert extra["got_in_after_waiting"] == 0
    ## a start that logs a vault in was kept ready for no one
    assert extra["warm_starts"] == 0


def test_a_start_id_is_forgotten_120_seconds_after_the_start(
    env: Env, monkeypatch: pytest.MonkeyPatch
):
    start_id = "forgotten-" + "z" * 24
    first = env.request("POST", "/demo/start", data={"start_id": start_id})
    assert first.status_code == 303
    later = time.monotonic() + 121
    monkeypatch.setattr(env.demo, "clock", lambda: later)
    second = env.request("POST", "/demo/start", data={"start_id": start_id})
    assert second.status_code == 303
    assert second.headers["location"] == "/"
    assert second.cookies[ACCOUNT_COOKIE] != first.cookies[ACCOUNT_COOKIE]
    assert len(env.controller.taken) == 2


def test_a_different_id_an_invalid_id_or_no_id_starts_a_new_demo(env: Env):
    responses = [
        env.request("POST", "/demo/start", data={"start_id": "first-" + "a" * 24}),
        env.request("POST", "/demo/start", data={"start_id": "second-" + "b" * 24}),
        env.request("POST", "/demo/start", data={"start_id": "short"}),
        env.request("POST", "/demo/start"),
    ]
    assert len(env.controller.taken) == 4
    tokens = set()
    for response in responses:
        assert response.status_code == 303
        assert response.headers["location"] == "/"
        tokens.add(response.cookies[ACCOUNT_COOKIE])
    assert len(tokens) == 4


def test_a_start_that_found_the_demo_full_answers_every_post_of_its_id(tmp_path: Path):
    with open_env(tmp_path, FakeController(ready=[], full=True)) as env:
        start_id = "full-" + "f" * 28
        for _ in range(2):
            response = env.request("POST", "/demo/start", data={"start_id": start_id})
            assert response.status_code == 303
            assert response.headers["location"] == "/demo?note=full"
            assert set(response.cookies) == set()
        assert env.controller.taken == []
        assert env.demo.counters.extra()["turned_away_full"] == 1


def test_only_retry_1_skips_a_refusal_without_a_start_id(tmp_path: Path):
    with open_env(tmp_path, FakeController(ready=[], full=True)) as env:
        first = env.request("POST", "/demo/start", data={"retry": "01"})
        assert first.headers["location"] == "/demo?note=full"
        assert env.demo.counters.extra()["turned_away_full"] == 1
        retry = env.request("POST", "/demo/start", data={"retry": "1"})
        assert retry.headers["location"] == "/demo?note=full"
        assert env.demo.counters.extra()["turned_away_full"] == 0


def test_a_start_body_over_the_limit_answers_413_and_takes_no_vault(env: Env):
    body = b"start_id=" + b"x" * 2000
    response = env.request("POST", "/demo/start", content=body)
    assert response.status_code == 413
    assert response.text == TOO_LARGE
    assert env.controller.taken == []
    assert env.request("POST", "/demo/start").status_code == 303


def test_a_start_over_a_table_full_of_running_starts_is_refused(
    env: Env, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(demo_gateway, "START_IDS_MAX", 1)

    async def never() -> demo_gateway.Outcome:
        await asyncio.Event().wait()
        return "failed"

    async def hold() -> asyncio.Task[demo_gateway.Outcome]:
        task = asyncio.create_task(never())
        env.demo.starts["held-" + "h" * 24] = demo_gateway.Start(task)
        return task

    task = env.call(hold)
    response = env.request("POST", "/demo/start", data={"start_id": "new-" + "n" * 28})
    assert response.status_code == 303
    assert response.headers["location"] == "/demo?note=failed"
    assert env.controller.taken == []

    async def drop() -> None:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    env.call(drop)


BLOCKED_NAME = re.compile(r"cookie|consent|gdpr|privacy|banner|notice", re.IGNORECASE)
ATTRIBUTE = re.compile(r'\b(?:id|class)="([^"]*)"')
EXTENSION_ACCEPT_ID = "btn-give-cookie-consent"
EXTENSION_ACCEPT_BUTTON = (
    f'<button type="submit" id="{EXTENSION_ACCEPT_ID}" aria-describedby="accept-help">'
    "Accept</button>"
)


def blocked_names(page: str) -> list[str]:
    """The id and class values that content blockers with cookie banner lists hide on any site.

    The Accept button's id is allowed: the extension I still don't care about cookies clicks it.
    """
    return [
        value
        for value in ATTRIBUTE.findall(page)
        if BLOCKED_NAME.search(value) and value != EXTENSION_ACCEPT_ID
    ]


@pytest.mark.parametrize("secure", [False, True])
def test_the_demo_asks_before_storing_anything(tmp_path: Path, secure: bool):
    with open_env(tmp_path, cookie_notice=True, secure_cookies=secure) as env:
        page = env.request("GET", "/demo")
        assert page.status_code == 200
        assert START_SCRIPT in page.text
        assert page.text.lower().count("<script") == 1
        assert 'method="post" action="/demo/consent"' in page.text
        assert 'formmethod="get" formaction="/demo" name="note" value="declined"' in page.text
        assert "Accept</button>" in page.text
        assert "Decline" in page.text
        assert "Start demo" not in page.text
        assert "bwtidy needs cookies to log you in." in page.text
        assert page.text.count('aria-describedby="accept-help"') == 2
        assert '<p id="accept-help">' in page.text
        assert blocked_names(page.text) == []
        assert page.text.count(EXTENSION_ACCEPT_ID) == 1
        assert EXTENSION_ACCEPT_BUTTON in page.text
        assert set_cookies(page) == {}

        declined = env.request("GET", "/demo?note=declined")
        assert declined.status_code == 200
        assert "bwtidy cannot log you in without cookies." in declined.text
        assert '<a href="/demo">Change answer</a>' in declined.text
        assert "Start demo" not in declined.text
        assert blocked_names(declined.text) == []
        assert EXTENSION_ACCEPT_ID not in declined.text
        assert set_cookies(declined) == {}
        for method, path in (
            ("POST", "/demo/start"),
            ("POST", "/demo/end"),
            ("DELETE", "/gateway/account"),
        ):
            refused = env.request(method, path)
            assert refused.status_code == 403
            assert refused.text == "Accept cookies to continue."
            assert set_cookies(refused) == {}
        cross_site = env.request("POST", "/demo/consent", headers={"Sec-Fetch-Site": "cross-site"})
        assert cross_site.status_code == 403
        assert set_cookies(cross_site) == {}
        assert env.controller.taken == []

        accepted = env.request("POST", "/demo/consent")
        assert accepted.status_code == 303
        assert accepted.headers["location"] == "/demo"
        assert set(accepted.cookies) == {CONSENT_COOKIE}
        assert accepted.cookies[CONSENT_COOKIE] == CONSENT_ACCEPTED
        [header] = set_cookies(accepted).values()
        assert "max-age=31536000" in header
        assert "samesite=lax" in header
        assert "path=/" in header
        assert ("; secure" in header) is secure
        assert "httponly" not in header
        assert env.controller.taken == []

        consent = {CONSENT_COOKIE: CONSENT_ACCEPTED}
        page = env.request("GET", "/demo", consent)
        assert '<form method="post" action="/demo/start">' in page.text
        assert "Start demo" in page.text
        assert EXTENSION_ACCEPT_ID not in page.text
        started = env.request("POST", "/demo/start", consent)
        assert started.status_code == 303
        assert started.headers["location"] == "/"
        assert set(started.cookies) == {ACCOUNT_COOKIE, SESSION_COOKIE}
        assert len(env.controller.taken) == 1
        cookies = {**consent, **dict(started.cookies)}
        assert env.request("GET", "/", cookies).status_code == 200
        state = env.request("GET", "/gateway/account", cookies)
        assert state.json()["cookieNotice"] is True
        assert env.request("GET", "/api/session", cookies).status_code == 200


def test_a_note_comes_from_its_fixed_text_only(env: Env):
    assert NOTES["free"] in env.request("GET", "/demo?note=free").text
    page = env.request("GET", "/demo?note=%3Cscript%3E").text
    assert "<script>" not in page
    assert 'class="note"' not in page


def test_start_logs_the_vault_in_server_side_and_hands_out_both_cookies(
    env: Env, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO)
    response = env.request("POST", "/demo/start")
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    address = env.controller.taken[0]
    password = f"password-of-{address.split('@')[0]}"
    cookies = set_cookies(response)
    assert set(cookies) == {ACCOUNT_COOKIE, SESSION_COOKIE}
    for header in cookies.values():
        assert "httponly" in header
        assert "samesite=strict" in header
        assert "path=/" in header
    seen = env.seen(address)
    assert [line[:2] for line in seen] == LOGIN_SEQUENCE
    assert json.loads(seen[0][2]) == {"server": SERVER, "email": address, "password": password}
    assert not (env.directory(address) / ".pending").exists()
    assert password not in response.text
    assert all(password not in value for value in response.headers.values())
    assert password not in caplog.text
    session = env.request(
        "GET",
        "/api/session",
        {
            ACCOUNT_COOKIE: response.cookies[ACCOUNT_COOKIE],
            SESSION_COOKIE: response.cookies[SESSION_COOKIE],
        },
    )
    assert session.json()["cookie"] == f"{SESSION_COOKIE}={response.cookies[SESSION_COOKIE]}"


def test_a_start_without_a_ready_vault_shows_the_busy_note(tmp_path: Path):
    with open_env(tmp_path, FakeController(ready=[])) as env:
        response = env.request("POST", "/demo/start")
        assert response.status_code == 303
        assert response.headers["location"] == "/demo?note=free"
        assert NOTES["free"] in env.request("GET", response.headers["location"]).text
        assert ACCOUNT_COOKIE not in response.cookies


def test_a_start_with_every_vault_handed_out_shows_the_full_note(tmp_path: Path):
    with open_env(tmp_path, FakeController(ready=[], full=True)) as env:
        response = env.request("POST", "/demo/start")
        assert response.headers["location"] == "/demo?note=full"
        assert ACCOUNT_COOKIE not in response.cookies
        assert env.controller.released == []


def test_a_start_over_the_worker_cap_shows_the_full_note_and_releases_its_vault(tmp_path: Path):
    with open_env(tmp_path, max_workers=1) as env:
        env.start()
        response = env.request("POST", "/demo/start")
        assert response.headers["location"] == "/demo?note=full"
        second = env.controller.taken[1]
        assert env.controller.released == [second]
        assert not env.directory(second).exists()
        assert len(env.running()) == 1
        assert env.demo.counters.extra()["turned_away_full"] == 1
        retry = env.request("POST", "/demo/start", data={"retry": "1"})
        assert retry.headers["location"] == "/demo?note=full"
        assert env.demo.counters.extra()["turned_away_full"] == 0


def test_the_fake_worker_exits_during_a_response(tmp_path: Path):
    worker = tmp_path / "worker"
    worker.write_text(FAKE_WORKER)
    worker.chmod(0o755)
    socket_path = tmp_path / "app.sock"
    responding = tmp_path / "responding"
    terminating = tmp_path / "terminating"
    release = tmp_path / "release"
    log_path = tmp_path / "isolated-worker.log"
    with log_path.open("w") as log:
        proc = subprocess.Popen(
            [str(worker)],
            cwd=tmp_path,
            env={
                "BWTIDY_SOCKET": str(socket_path),
                "BWTIDY_TEST_RESPONSE_MARKER": str(responding),
                "BWTIDY_TEST_SIGTERM_MARKER": str(terminating),
                "BWTIDY_TEST_SIGTERM_RELEASE": str(release),
            },
            stdout=log,
            stderr=log,
        )
    client: socket.socket | None = None
    try:
        wait_for(socket_path.exists, "the fake worker's socket", timeout=2.0)
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(2.0)
        client.connect(str(socket_path))
        client.sendall(b"GET /test/buffered HTTP/1.1\r\nHost: worker\r\n\r\n")
        wait_for(responding.exists, "the fake worker's buffered response", timeout=2.0)
        proc.send_signal(signal.SIGTERM)
        wait_for(terminating.exists, "the fake worker's signal handler", timeout=2.0)
        client.close()
        client = None
        release.touch()
        try:
            assert proc.wait(timeout=2.0) == 0
        except subprocess.TimeoutExpired:
            pytest.fail(f"The fake worker survived SIGTERM\n{log_path.read_text()}")
    finally:
        if client is not None:
            client.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=2.0)


def test_a_failed_login_leaves_nothing_behind(tmp_path: Path):
    controller = FakeController()
    controller.passwords[controller.ready[0]] = WRONG
    with open_env(tmp_path, controller) as env:
        response = env.request("POST", "/demo/start")
        assert response.headers["location"] == "/demo?note=failed"
        address = controller.taken[0]
        assert controller.released == [address]
        assert not env.directory(address).exists()
        assert env.running() == []


def test_a_cross_site_start_takes_no_vault(env: Env):
    response = env.request("POST", "/demo/start", headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403
    assert env.controller.taken == []


def test_a_second_start_ends_the_first_demo(env: Env):
    first = env.start()
    response = env.request("POST", "/demo/start", first)
    assert response.status_code == 303
    assert env.controller.released == [env.controller.taken[0]]
    assert not env.directory(env.controller.taken[0]).exists()
    assert len(env.running()) == 1


def test_end_demo_deletes_the_account_and_releases_it_once(env: Env):
    cookies = env.start()
    address = env.controller.taken[0]
    response = env.request("POST", "/demo/end", cookies)
    assert response.status_code == 303
    assert response.headers["location"] == "/demo"
    for header in set_cookies(response).values():
        assert "max-age=0" in header
    assert not env.directory(address).exists()
    assert env.controller.release_calls == [address]
    assert env.running() == []
    assert env.request("GET", "/", cookies).headers["location"] == "/demo"


def test_switch_account_ends_the_demo(env: Env):
    cookies = env.start()
    address = env.controller.taken[0]
    response = env.request("DELETE", "/gateway/account", cookies)
    assert response.status_code == 204
    assert "max-age=0" in set_cookies(response)[ACCOUNT_COOKIE]
    assert not env.directory(address).exists()
    assert env.controller.release_calls == [address]


def test_the_end_of_the_session_deletes_the_account(env: Env):
    env.start()
    address = env.controller.taken[0]
    worker = env.running()[0]
    worker.proc.terminate()
    wait_for(lambda: env.controller.released == [address], "the release")
    assert not env.directory(address).exists()


def test_a_release_vaultwarden_refused_is_tried_again(env: Env):
    env.controller.fail_releases = 2
    cookies = env.start()
    address = env.controller.taken[0]
    env.request("POST", "/demo/end", cookies)
    assert env.controller.release_calls == [address] * 3
    assert env.controller.released == [address]


def test_the_hard_maximum_ends_a_demo_and_cleanup_runs_once(tmp_path: Path):
    with open_env(tmp_path, demo={"session_max": 0.3, "max_poll": 0.05}) as env:
        cookies = env.start()
        address = env.controller.taken[0]
        worker = env.running()[0]
        ## the session ends on its own just as the hard maximum stops the worker
        time.sleep(0.25)
        worker.proc.terminate()
        wait_for(lambda: env.controller.released == [address], "the release")
        wait_for(lambda: env.running() == [], "the worker's exit")
        env.call(env.demo.cleanup, worker)
        env.call(env.demo.end_account, worker.key)
        assert env.controller.release_calls == [address]
        assert not env.directory(address).exists()
        assert env.request("GET", "/", cookies).headers["location"] == "/demo"


def test_the_hard_maximum_stops_an_active_demo(tmp_path: Path):
    with open_env(tmp_path, demo={"session_max": 0.3, "max_poll": 0.05}) as env:
        cookies = env.start()
        address = env.controller.taken[0]
        while env.controller.released == []:
            env.request("POST", "/api/session/heartbeat", cookies)
            time.sleep(0.05)
        assert env.controller.release_calls == [address]
        wait_for(lambda: not env.directory(address).exists(), "the deletion")


def test_the_start_deletes_every_account_left_from_before(tmp_path: Path):
    old = email("old")
    stranger = "someone@example.test"
    for address in (old, stranger):
        for sub in ("app", "bw", "run", "home"):
            (tmp_path / "a" / "vaultwarden" / address / sub).mkdir(parents=True)
    unfinished = tmp_path / "a" / "vaultwarden" / f".new-{email('new')}"
    unfinished.mkdir()
    orphan = tmp_path / "b" / "vaultwarden" / email("orphan")
    orphan.mkdir(parents=True)
    (orphan / "2026-11-20T10-00-00Z.json.gpg").write_text("x")
    with open_env(tmp_path, backups_root=tmp_path / "b") as env:
        assert not (tmp_path / "a" / "vaultwarden" / old).exists()
        assert not (tmp_path / "a" / "vaultwarden" / stranger).exists()
        assert not unfinished.exists()
        assert not orphan.exists()
        assert sorted(env.controller.released) == sorted([email("new"), old, email("orphan")])


def test_the_backups_go_with_the_account(tmp_path: Path):
    with open_env(tmp_path, backups_root=tmp_path / "b") as env:
        cookies = env.start()
        address = env.controller.taken[0]
        backups = tmp_path / "b" / "vaultwarden" / address
        assert backups.is_dir()
        (backups / "2026-11-26T10-00-00Z.json.gpg").write_text("x")
        env.request("POST", "/demo/end", cookies)
        assert not backups.exists()
        assert not env.directory(address).exists()


@pytest.mark.parametrize("path", ["/", "/index.html"])
def test_the_app_carries_the_banner(env: Env, path: str):
    cookies = env.start()
    response = env.request("GET", path, cookies)
    assert response.status_code == 200
    page = response.text
    banner = page.index('id="demo-banner"')
    assert page.index("<body>") < banner < page.index('<div id="root">')
    assert "your vault is deleted when the session ends" in page
    assert '<form method="post" action="/demo/end">' in page


def test_the_app_loads_the_activity_script_deferred(env: Env):
    page = env.request("GET", "/", env.start()).text
    tag = '<script src="/demo/static/activity.js" defer></script>'
    assert page.index("<head>") < page.index(tag) < page.index("</head>")
    answer = env.request("GET", "/demo/static/activity.js")
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "text/javascript; charset=utf-8"
    script = answer.text
    assert "TICK_MS = 30000" in script
    assert '["pointerdown", "keydown", "wheel", "scroll"]' in script
    assert "{ capture: true, passive: true }" in script
    assert 'report("load")' in script
    assert 'report("active")' in script
    assert '"/demo/activity?kind=" + kind' in script
    assert 'credentials: "same-origin"' in script
    assert "body" not in script


@contextlib.contextmanager
def stats_on(tmp_path: Path) -> Generator[Env]:
    with open_env(tmp_path, stats=True, stats_db=tmp_path / "stats.db") as env:
        yield env


def ended_sample(env: Env) -> dict[str, Any]:
    """The extra of a capacity sample taken now."""
    env.call(env.gateway.recorder.sample)
    env.call(env.gateway.recorder.flush)
    conn = sqlite3.connect(env.root / "stats.db")
    try:
        (extra,) = conn.execute("SELECT extra FROM capacity ORDER BY rowid DESC").fetchone()
    finally:
        conn.close()
    found = json.loads(extra)
    return {name: found[name] for name in ("ended_active", "ended_unloaded")}


UNCOUNTED_KEY = "operator-key-0123456789abcdef"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (f"uncounted={UNCOUNTED_KEY}", "uncounted=REDACTED"),
        ("uncounted=wrong", "uncounted=REDACTED"),
        ("uncounted=", "uncounted=REDACTED"),
        ("uncounted", "uncounted=REDACTED"),
        (f"uncounted=%6F{UNCOUNTED_KEY[1:]}", "uncounted=REDACTED"),
        (
            f"x=1&uncounted=wrong&uncounted={UNCOUNTED_KEY}",
            "x=1&uncounted=REDACTED&uncounted=REDACTED",
        ),
        (f"%75ncounted={UNCOUNTED_KEY}", "uncounted=REDACTED"),
        ("other=uncounted&flag", "other=uncounted&flag"),
    ],
)
def test_access_log_hides_the_uncounted_key(query: str, expected: str):
    ## dictConfig closes existing handlers, so use a process of its own.
    emit = """
import logging.config
import sys
from bwtidy_demo.gateway import demo_log_config

logging.config.dictConfig(demo_log_config())
logging.getLogger("uvicorn.access").info(
    '%s - "%s %s HTTP/%s" %d', "client:1234", "GET", sys.argv[1], "1.1", 303
)
"""
    other = "next=%2fdemo+page"
    result = subprocess.run(
        [sys.executable, "-c", emit, f"/demo?{query}&{other}"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert UNCOUNTED_KEY not in result.stdout
    assert f'client:1234 - "GET /demo?{expected}&{other} HTTP/1.1" 303' in result.stdout


def views(env: Env) -> int:
    env.call(env.gateway.recorder.flush)
    conn = sqlite3.connect(env.root / "stats.db")
    try:
        (count,) = conn.execute("SELECT coalesce(sum(count), 0) FROM demo_views").fetchone()
    finally:
        conn.close()
    return count


@pytest.mark.parametrize("secure", [False, True])
def test_the_uncounted_key_sets_its_cookie_without_a_view(tmp_path: Path, secure: bool):
    demo = {"uncounted_key": UNCOUNTED_KEY}
    with open_env(
        tmp_path, demo=demo, stats=True, stats_db=tmp_path / "stats.db", secure_cookies=secure
    ) as env:
        answer = env.request("GET", f"/demo?uncounted={UNCOUNTED_KEY}")
        assert answer.status_code == 303
        assert answer.headers["location"] == "/demo"
        assert answer.cookies[demo_gateway.UNCOUNTED_COOKIE] == UNCOUNTED_KEY
        header = set_cookies(answer)[demo_gateway.UNCOUNTED_COOKIE]
        assert "max-age=31536000" in header
        assert "httponly" in header
        assert "samesite=strict" in header
        assert "path=/demo;" in header or header.endswith("path=/demo")
        assert ("; secure" in header) is secure
        assert UNCOUNTED_KEY not in answer.text
        for wrong in ("guess", "", UNCOUNTED_KEY + "x", UNCOUNTED_KEY[:-1]):
            refused = env.request("GET", "/demo", params={"uncounted": wrong})
            assert refused.status_code == 303
            assert refused.headers["location"] == "/demo"
            assert set_cookies(refused) == {}
        assert views(env) == 0


def test_with_no_uncounted_key_the_parameter_is_ignored(tmp_path: Path):
    with stats_on(tmp_path) as env:
        page = env.request("GET", f"/demo?uncounted={UNCOUNTED_KEY}")
        assert page.status_code == 200
        assert "Start demo" in page.text
        assert set_cookies(page) == {}
        assert views(env) == 1


def test_an_activity_report_without_a_live_demo_records_nothing(tmp_path: Path):
    with stats_on(tmp_path) as env:
        cookies = env.start()
        for sent in ({}, {ACCOUNT_COOKIE: "unknown"}):
            for kind in ("load", "active"):
                answer = env.request("POST", f"/demo/activity?kind={kind}", sent)
                assert answer.status_code == 204
                assert answer.content == b""
        cross = env.request(
            "POST",
            "/demo/activity?kind=load",
            cookies,
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert (cross.status_code, cross.text) == (403, demo_gateway.CROSS_SITE)
        env.request("POST", "/demo/end", cookies)
        ## a tab left open after its demo ended stays quiet
        assert env.request("POST", "/demo/activity?kind=active", cookies).status_code == 204
        assert ended_sample(env) == {"ended_active": [], "ended_unloaded": 1}


def test_active_time_grows_no_faster_than_the_wall_clock(tmp_path: Path):
    with stats_on(tmp_path) as env:
        clock = [1000.0]
        env.demo.clock = lambda: clock[0]
        cookies = env.start()
        assert env.request("POST", "/demo/activity?kind=load", cookies).status_code == 204
        for step in (0, 30, 30, 5):
            clock[0] += step
            answer = env.request("POST", "/demo/activity?kind=active", cookies)
            assert answer.status_code == 204
        env.request("POST", "/demo/end", cookies)
        assert ended_sample(env) == {"ended_active": [90], "ended_unloaded": 0}
        ## each ended demo counts in one sample only
        assert ended_sample(env) == {"ended_active": [], "ended_unloaded": 0}


def test_a_demo_ended_without_a_report_never_loaded(tmp_path: Path):
    with stats_on(tmp_path) as env:
        env.start()
        worker = env.running()[0]
        worker.proc.terminate()
        wait_for(lambda: env.controller.released != [], "the release")
        assert ended_sample(env) == {"ended_active": [], "ended_unloaded": 1}


def test_with_the_stats_off_the_reports_keep_nothing(env: Env):
    cookies = env.start()
    assert env.request("POST", "/demo/activity?kind=load", cookies).status_code == 204
    assert env.demo.activity == {}
    env.request("POST", "/demo/end", cookies)
    assert env.demo.counters.ended_unloaded == 0


@pytest.mark.parametrize(
    ("sent", "passed"),
    [
        ({"days": 90}, {"days": 1}),
        ({"days": None}, {"days": 1}),
        ({}, {"days": 1}),
        (None, {"days": 1}),
        ({"days": 1}, {"days": 1}),
        ({"days": 0}, {"days": 0}),
        ({"days": "7"}, {"days": "7"}),
    ],
)
def test_an_mcp_token_lives_one_day_at_most(env: Env, sent: Any, passed: Any):
    cookies = env.start()
    kwargs = {} if sent is None else {"json": sent}
    response = env.request("POST", "/api/mcp/token", cookies, **kwargs)
    assert json.loads(response.json()["body"]) == passed


def test_the_mcp_token_cap_holds_for_every_spelling_and_a_large_body(env: Env):
    cookies = env.start()
    status, content = raw(env, "POST", "/api/mcp/./token", cookies, b'{"days": 365}')
    assert status == 200
    assert json.loads(json.loads(content)["body"]) == {"days": 1}
    status, content = raw(env, "POST", "/api/mcp/token/", cookies, b'{"days": null}')
    assert json.loads(json.loads(content)["body"]) == {"days": 1}
    address = env.controller.taken[0]
    before = env.seen(address)
    large = json.dumps({"days": 1, "pad": "x" * 10000}).encode()
    status, _ = raw(env, "POST", "/api/mcp/token", cookies, large)
    assert status == 413
    assert env.seen(address) == before


def test_the_settings_the_demo_depends_on(tmp_path: Path):
    settings = demo_settings()
    good = gateway_settings(tmp_path)
    assert "<body>" in read_index(good, settings)
    bad = [
        gateway_settings(tmp_path, allowed_servers=frozenset()),
        gateway_settings(tmp_path, allowed_servers=frozenset({SERVER, "https://vault.example"})),
        gateway_settings(tmp_path, static_dir=None),
        gateway_settings(tmp_path, static_dir=tmp_path / "missing"),
    ]
    for gateway in bad:
        with pytest.raises(SettingsError):
            read_index(gateway, settings)
    (tmp_path / "static" / "index.html").write_text("<html></html>")
    with pytest.raises(SettingsError, match="no <body>"):
        read_index(good, settings)


def test_an_index_without_a_head_is_refused(tmp_path: Path):
    settings = demo_settings()
    good = gateway_settings(tmp_path)
    (tmp_path / "static" / "index.html").write_text("<html><body></body></html>")
    with pytest.raises(SettingsError, match="no <head>"):
        read_index(good, settings)


def test_the_demo_settings_from_the_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for name in (
        "DEMO_CONTROLLER_URL",
        "DEMO_SESSION_MAX",
        "DEMO_STATS_DEMOS",
        "DEMO_SERVER",
        "DEMO_WARM",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEMO_SECRETS", str(tmp_path))
    with pytest.raises(SettingsError, match="DEMO_CONTROLLER_URL"):
        DemoSettings.from_env()
    monkeypatch.setenv("DEMO_CONTROLLER_URL", "http://controller:8100/")
    with pytest.raises(SettingsError, match="controller-token"):
        DemoSettings.from_env()
    (tmp_path / "controller-token").write_text(TOKEN + "\n")
    settings = DemoSettings.from_env()
    assert settings.controller_url == "http://controller:8100"
    assert settings.controller_token == TOKEN
    assert settings.server == SERVER
    assert settings.session_max == 2700
    assert settings.stats_demos == 30
    assert settings.warm == 1
    assert settings.warm_heartbeat == 30
    assert settings.warm_activity == 300
    assert TOKEN not in repr(settings)
    for value, warm in (("0", 0), ("6", 6)):
        monkeypatch.setenv("DEMO_WARM", value)
        assert DemoSettings.from_env().warm == warm
    for value in ("-1", "abc", "7"):
        monkeypatch.setenv("DEMO_WARM", value)
        with pytest.raises(SettingsError, match="DEMO_WARM must be a whole number from 0 to 6"):
            DemoSettings.from_env()
    monkeypatch.delenv("DEMO_WARM")
    monkeypatch.setenv("DEMO_SESSION_MAX", "nope")
    with pytest.raises(SettingsError, match="DEMO_SESSION_MAX"):
        DemoSettings.from_env()


def test_the_uncounted_key_must_be_long_and_plain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEMO_CONTROLLER_URL", "http://controller:8100")
    monkeypatch.setenv("DEMO_SECRETS", str(tmp_path))
    (tmp_path / "controller-token").write_text(TOKEN + "\n")
    monkeypatch.delenv("DEMO_UNCOUNTED_KEY", raising=False)
    assert DemoSettings.from_env().uncounted_key == ""
    monkeypatch.setenv("DEMO_UNCOUNTED_KEY", "")
    assert DemoSettings.from_env().uncounted_key == ""
    monkeypatch.setenv("DEMO_UNCOUNTED_KEY", UNCOUNTED_KEY)
    settings = DemoSettings.from_env()
    assert settings.uncounted_key == UNCOUNTED_KEY
    assert UNCOUNTED_KEY not in repr(settings)
    for value in ("short-key-15chr", "a-key-with-a space", "a-key-with-an-é", "a.key.with.dots"):
        monkeypatch.setenv("DEMO_UNCOUNTED_KEY", value)
        with pytest.raises(SettingsError, match="DEMO_UNCOUNTED_KEY") as raised:
            DemoSettings.from_env()
        assert value not in str(raised.value)


@pytest.mark.parametrize("value", ["0", "1001", "abc"])
def test_demo_stats_demos_must_be_from_1_to_1000(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
):
    monkeypatch.setenv("DEMO_CONTROLLER_URL", "http://controller:8100")
    monkeypatch.setenv("DEMO_SECRETS", str(tmp_path))
    (tmp_path / "controller-token").write_text(TOKEN + "\n")
    monkeypatch.setenv("DEMO_STATS_DEMOS", "1000")
    assert DemoSettings.from_env().stats_demos == 1000
    monkeypatch.setenv("DEMO_STATS_DEMOS", value)
    with pytest.raises(
        SettingsError, match="DEMO_STATS_DEMOS must be a whole number from 1 to 1000"
    ):
        DemoSettings.from_env()


def test_a_docs_page_has_the_demo_note_at_the_top_of_its_content(env: Env):
    response = env.request("GET", "/docs/tutorial/first-cleanup/")
    assert response.status_code == 200
    page = response.text
    assert "data-demo-note" in page
    assert page.index("data-demo-note") < page.index("<h1>")
    assert page.index('md-content__inner md-typeset">') < page.index("data-demo-note")
    assert "deleted when the session ends (after 45 minutes at most, or " in page
    assert 'href="/demo"' in page
    assert "/mcp" not in page
    assert response.headers["content-length"] == str(len(response.content))
    assert response.headers["cache-control"] == "no-store"


def test_a_conditional_request_for_a_docs_page_still_gets_the_note(env: Env):
    first = env.request("GET", "/docs/tutorial/first-cleanup/")
    again = env.request(
        "GET", "/docs/tutorial/first-cleanup/", headers={"If-None-Match": "x", "Range": "bytes=0-5"}
    )
    assert first.status_code == again.status_code == 200
    assert "data-demo-note" in again.text


def test_the_mcp_page_names_the_plain_address_from_the_request_host(env: Env):
    page = env.request("GET", "/docs/tutorial/mcp/", headers={"Host": "localhost:8770"}).text
    assert "<code>http://localhost:8770/mcp</code>" in page
    assert "A token lives at most 1 day." in page


def test_the_mcp_page_names_the_public_host_when_cookies_are_secure(tmp_path: Path):
    with open_env(tmp_path, demo={"public_host": "demo.example.org"}, secure_cookies=True) as env:
        page = env.request("GET", "/docs/tutorial/mcp/", headers={"Host": "other"}).text
        assert "<code>https://demo.example.org/mcp</code>" in page
        assert "other" not in page
        assert "/mcp" not in env.request("GET", "/docs/tutorial/first-cleanup/").text


def test_a_host_in_the_mcp_address_is_escaped(env: Env):
    page = env.request("GET", "/docs/tutorial/mcp/", headers={"Host": "a<b>"}).text
    assert "a<b>" not in page


def test_a_page_outside_the_docs_and_a_docs_asset_are_untouched(env: Env):
    assert env.request("GET", "/docs/style.css").text == "body { color: red }"
    assert "data-demo-note" not in env.request("GET", "/demo").text
    assert "data-demo-note" not in env.request("GET", "/docs/../index.html").text


## --- warm sessions (dev/demo.md, Start flow)


def wait_warm(env: Env, count: int = 1) -> None:
    wait_for(lambda: len(env.demo.ready) == count, f"{count} warm sessions")


def routed(env: Env, response: httpx.Response) -> str:
    """The email of the demo the answer's routing cookie leads to."""
    key = env.gateway.route(response.cookies[ACCOUNT_COOKIE])
    assert key is not None
    return key.email


def test_one_session_is_warmed_after_the_start_and_a_click_takes_it(tmp_path: Path):
    with open_env(tmp_path, demo={"warm": 1}) as env:
        wait_warm(env)
        [warm] = env.controller.taken
        assert len(env.running()) == 1
        assert [line[:2] for line in env.seen(warm)] == LOGIN_SEQUENCE
        ## no routing cookie before the click, so no browser reaches the worker
        assert env.gateway._routes == {}
        extra = env.demo.counters.extra()
        assert extra["warm"] == 1
        assert extra["sessions"] == 0
        response = env.request("POST", "/demo/start")
        assert response.status_code == 303
        assert response.headers["location"] == "/"
        assert set(response.cookies) == {ACCOUNT_COOKIE, SESSION_COOKIE}
        assert routed(env, response) == warm
        cookies = dict(response.cookies)
        assert env.request("GET", "/", cookies).status_code == 200
        session = env.request("GET", "/api/session", cookies)
        assert session.json()["cookie"] == f"{SESSION_COOKIE}={cookies[SESSION_COOKIE]}"
        ## the next one is warmed at once
        wait_for(lambda: len(env.controller.taken) == 2 and len(env.demo.ready) == 1, "the next")
        assert env.demo.ready[0].key.email == env.controller.taken[1]
        extra = env.demo.counters.extra()
        assert extra["sessions"] == extra["warm_starts"] == 1
        assert env.demo.counters.extra()["warm_starts"] == 0
        assert len(env.gateway._routes) == 1
    ## the warm worker ends like every worker when the wrapper stops
    assert sorted(env.controller.released) == sorted(env.controller.taken)


def test_a_retry_can_get_a_warm_session(tmp_path: Path):
    with open_env(tmp_path, demo={"warm": 1}) as env:
        wait_warm(env)
        warm = env.demo.ready[0].key.email
        response = env.request("POST", "/demo/start", data={"retry": "1"})
        assert routed(env, response) == warm
        extra = env.demo.counters.extra()
        assert extra["sessions"] == extra["got_in_after_waiting"] == 1


def test_an_uncounted_warm_start_counts_nothing(tmp_path: Path):
    with open_env(tmp_path, demo={"warm": 1, "uncounted_key": UNCOUNTED_KEY}) as env:
        wait_warm(env)
        warm = env.demo.ready[0].key.email
        cookies = {demo_gateway.UNCOUNTED_COOKIE: UNCOUNTED_KEY}
        response = env.request("POST", "/demo/start", cookies=cookies)
        assert routed(env, response) == warm
        extra = env.demo.counters.extra()
        assert extra["sessions"] == extra["warm_starts"] == 0


def test_a_click_while_a_session_is_warmed_waits_for_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    gate = threading.Event()
    real = demo_gateway.log_in

    async def gated(worker: Any, vault: Any) -> str:
        await asyncio.to_thread(gate.wait, 30)
        return await real(worker, vault)

    monkeypatch.setattr(demo_gateway, "log_in", gated)
    try:
        with open_env(tmp_path, demo={"warm": 1}) as env:
            wait_for(lambda: env.demo.warming, "the warming")
            with ThreadPoolExecutor(max_workers=1) as pool:
                clicked = pool.submit(env.request, "POST", "/demo/start")
                wait_for(lambda: env.demo._claim is not None, "the click's claim")
                ## claimed by the click, so no longer warm
                assert env.demo.warm_count() == 0
                gate.set()
                response = clicked.result(timeout=30)
            assert response.status_code == 303
            assert response.headers["location"] == "/"
            assert routed(env, response) == env.controller.taken[0]
            assert env.demo.counters.extra()["warm_starts"] == 1
            wait_warm(env)
            assert env.demo.ready[0].key.email == env.controller.taken[1]
    finally:
        gate.set()


def test_two_clicks_at_once_get_two_different_sessions(tmp_path: Path):
    with open_env(tmp_path, demo={"warm": 1}) as env:
        wait_warm(env)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: env.request("POST", "/demo/start"), range(2)))
        for response in responses:
            assert response.status_code == 303
            assert response.headers["location"] == "/"
        assert routed(env, responses[0]) != routed(env, responses[1])
        sessions = {response.cookies[SESSION_COOKIE] for response in responses}
        assert len(sessions) == 2
        assert env.demo.counters.extra()["sessions"] == 2


def test_no_session_is_warmed_while_visitors_take_every_worker(tmp_path: Path):
    with open_env(tmp_path, demo={"warm": 1}, max_workers=1) as env:
        wait_warm(env)
        assert routed(env, env.request("POST", "/demo/start")) == env.controller.taken[0]
        time.sleep(0.2)
        assert env.demo.ready == []
        assert not env.demo.warming
        assert len(env.controller.taken) == 1
        ## the warming refused itself, so only the visitor past the cap counts as turned away
        response = env.request("POST", "/demo/start")
        assert response.headers["location"] == "/demo?note=full"
        second = env.controller.taken[1]
        assert env.controller.released == [second]
        assert len(env.running()) == 1
        assert env.gateway.workers.take_turned_away() == 1
        assert env.demo.counters.extra()["turned_away_full"] == 1


def test_a_failed_warm_login_waits_before_taking_the_next_vault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    first, second = email("amber"), email("birch")
    controller = FakeController(ready=[first, second])
    controller.passwords[first] = WRONG
    keep_warm = demo_gateway.Demo.keep_warm
    timed_out = []

    async def controlled(demo: demo_gateway.Demo) -> None:
        wake = demo._wake
        wait = wake.wait

        async def fast_forward():
            if not wake.is_set() and controller.taken == [first]:
                timed_out.append(first)
                raise TimeoutError
            return await wait()

        monkeypatch.setattr(wake, "wait", fast_forward)
        await keep_warm(demo)

    monkeypatch.setattr(demo_gateway.Demo, "keep_warm", controlled)
    with open_env(tmp_path, controller, demo={"warm": 1}, max_workers=1) as env:
        wait_warm(env)
        assert timed_out == [first]
        assert controller.released == [first]
        assert not env.directory(first).exists()
        assert env.demo.ready[0].key.email == second


def test_a_visitor_wakes_the_retry_after_a_failed_warm_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(demo_gateway, "WARM_RETRY", 300)
    first, visitor, next_warm = email("amber"), email("birch"), email("cedar")
    controller = FakeController(ready=[first, visitor, next_warm])
    controller.passwords[first] = WRONG
    with open_env(tmp_path, controller, demo={"warm": 1}, max_workers=2) as env:
        wait_for(lambda: controller.released == [first] and not env.demo.warming, "the retry wait")
        assert controller.taken == [first]
        assert routed(env, env.request("POST", "/demo/start")) == visitor
        wait_warm(env)
        assert env.demo.ready[0].key.email == next_warm


def test_a_ready_worker_exit_during_a_failed_warming_wakes_the_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(demo_gateway, "WARM_RETRY", 300)
    controller = FakeController()
    first, second, third, fourth = controller.ready[:4]
    controller.passwords[second] = WRONG
    take = demo_gateway.Demo.take

    async def stop_ready_worker(demo: demo_gateway.Demo):
        if controller.taken == [first]:
            await demo.gateway.workers.stop(demo.ready[0].worker)
        return await take(demo)

    monkeypatch.setattr(demo_gateway.Demo, "take", stop_ready_worker)
    with open_env(tmp_path, controller, demo={"warm": 2}, max_workers=2) as env:
        wait_warm(env, 2)
        assert controller.released == [first, second]
        assert [session.key.email for session in env.demo.ready] == [third, fourth]


def test_warming_retries_promptly_after_the_last_visitor_leaves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(demo_gateway, "WARM_RETRY", 0.05)
    controller = FakeController(ready=[email("amber")])
    with open_env(tmp_path, controller, demo={"warm": 1}, max_workers=1) as env:
        wait_warm(env)
        wake = env.demo._wake
        wait = wake.wait
        waits = 0

        async def fast_forward():
            nonlocal waits
            waits += 1
            ## Let ten retries time out while the visitor holds the only slot.
            if waits <= 10:
                raise TimeoutError
            return await wait()

        monkeypatch.setattr(wake, "wait", fast_forward)
        cookies = env.start()
        wait_for(lambda: waits == 11, "the long wait at capacity")
        assert env.request("POST", "/demo/end", cookies).status_code == 303
        ## The immediate attempt finds the controller still building the next vault.
        wait_for(lambda: waits >= 12, "the retry after the release")
        controller.ready.append(email("birch"))
        wait_warm(env)
        assert env.demo.ready[0].key.email == email("birch")


def recording_calls(monkeypatch: pytest.MonkeyPatch, failing: set[str]) -> list[tuple]:
    """Every call to a worker as (email, method, url, cookie). A heartbeat for an email in
    failing answers 500."""
    seen: list[tuple] = []
    real = demo_gateway.call

    async def recording(
        worker: Any, method: str, url: str, headers: Any = (), body: Any = None
    ) -> Any:
        headers = list(headers)
        seen.append((worker.key.email, method, url, dict(headers).get("cookie")))
        if url == "/api/session/heartbeat" and worker.key.email in failing:
            return 500, httpx.Headers(), None
        return await real(worker, method, url, headers, body)

    monkeypatch.setattr(demo_gateway, "call", recording)
    return seen


def test_a_warm_session_gets_a_heartbeat_and_now_and_then_an_activity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    seen = recording_calls(monkeypatch, set())
    demo = {"warm": 1, "warm_heartbeat": 0.05, "warm_activity": 0.2}
    with open_env(tmp_path, demo=demo) as env:
        wait_warm(env)
        session = env.demo.ready[0]

        def kept() -> list[tuple]:
            return [line for line in seen if line[2] in ("/api/session/heartbeat", "/api/session")]

        wait_for(lambda: sum(1 for line in kept() if line[1] == "GET") >= 2, "two activities")
        lines = kept()
        assert {line[3] for line in lines} == {f"{SESSION_COOKIE}={session.cookie}"}
        heartbeats = sum(1 for line in lines if line[1] == "POST")
        activities = len(lines) - heartbeats
        assert heartbeats >= 2 * activities
        assert ["GET", "/api/session"] in [line[:2] for line in env.seen(session.key.email)]


def test_a_failed_keep_alive_ends_the_session_and_warms_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    failing: set[str] = set()
    recording_calls(monkeypatch, failing)
    with open_env(tmp_path, demo={"warm": 1, "warm_heartbeat": 0.05}) as env:
        wait_warm(env)
        [first] = env.controller.taken
        failing.add(first)
        wait_for(lambda: env.controller.released == [first], "the release")
        assert not env.directory(first).exists()
        wait_for(
            lambda: len(env.demo.ready) == 1 and env.demo.ready[0].key.email != first,
            "another warm session",
        )
        assert len(env.running()) == 1
        assert env.demo.counters.extra()["sessions"] == 0


def test_demo_warm_0_warms_nothing(tmp_path: Path):
    with open_env(tmp_path, demo={"warm": 0}) as env:
        time.sleep(0.2)
        assert env.controller.taken == []
        assert env.running() == []
        response = env.request("POST", "/demo/start")
        assert response.status_code == 303
        assert routed(env, response) == env.controller.taken[0]
        time.sleep(0.2)
        assert len(env.controller.taken) == 1
        assert env.demo.ready == []


def test_the_hard_maximum_counts_from_the_hand_out(tmp_path: Path):
    with open_env(tmp_path, demo={"warm": 1, "session_max": 0.3, "max_poll": 0.05}) as env:
        wait_warm(env)
        [warm] = env.controller.taken
        time.sleep(0.5)
        assert env.controller.released == []
        assert env.demo.ready[0].key.email == warm
        clicked = time.monotonic()
        response = env.request("POST", "/demo/start")
        assert routed(env, response) == warm
        key = env.gateway.route(response.cookies[ACCOUNT_COOKIE])
        assert env.demo.started[key] >= clicked
        wait_for(lambda: warm in env.controller.released, "the hard maximum")
