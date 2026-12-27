"""The demo stack end to end (compose.demo.yaml), through its edge: scripts/demo-stack test.

The safety guarantee of the demo is tested here on the real containers: a visitor gets a vault
without typing anything, every route that would take a server, an email or a password answers
403, and neither the demo nor the controller (nor Vaultwarden) can open a connection out of
the stack. Then that the end of a demo deletes the account directory and the Vaultwarden user,
that the pool refills, and that the edge and DEMO_MAX limit the starts.

The tests run in the order of the file and share the stack: the two visitors are module
fixtures, a late test starts the stack again with DEMO_MAX=1 and puts the defaults back, and
a late one makes the stack anew over volumes of root, as an older version left them, and the
last one makes the edge anew from a copy of its files that only their owner may read.
A failure here is never a reason to weaken a test (dev/demo.md, Two guarantees).
"""

import asyncio
import http.client
import json
import os
import re
import socket
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit

import httpx2 as httpx
import pytest
from bwtidy.gateway.headers import APP_POLICY, DOCS_POLICY
from bwtidy.protocol import ACCOUNT_COOKIE, CONSENT_ACCEPTED, CONSENT_COOKIE, SESSION_COOKIE
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

from bwtidy_demo.controller import DOMAIN, ID
from bwtidy_demo.gateway import NOTES, REFUSED

pytestmark = pytest.mark.skipif(
    os.environ.get("DEMO_STACK") != "1",
    reason="needs the demo stack: scripts/demo-stack test",
)

ROOT = Path(__file__).resolve().parents[3]
DEMO_STACK = ROOT / "scripts" / "demo-stack"
URL = os.environ.get("DEMO_STACK_URL", "")
PROJECT = os.environ.get("DEMO_STACK_PROJECT", "")
ACCOUNTS = "/data/accounts"
## the controller's own user and group (dev/demo.md, Controller)
CONTROLLER = "10100"
## a uid of bwtidy's accounts, as a worker runs
WORKER = "70000"
## a start logs bw in, a new vault registers and imports: both take seconds, never minutes
REQUEST_TIMEOUT = 120.0
POOL_TIMEOUT = 240.0
## the default DEMO_POOL_READY of compose.demo.yaml
POOL_READY = 4
## the default DEMO_WARM of compose.demo.yaml: a vault taken and an account made ahead of a click
WARM = 1
## a start that found no vault free yet is tried again this often, within the edge's start rate
START_RETRY = 10.0
## a capacity sample comes every minute and stats.json is cached for one
STATS_TIMEOUT = 180.0
## real public servers, by name and by address: none may be reachable from a bwtidy container
OUTSIDE = [
    "vault.bitwarden.com:443",
    "identity.bitwarden.com:443",
    "api.bitwarden.com:443",
    "vault.bitwarden.eu:443",
    "1.1.1.1:443",
    "8.8.8.8:53",
]
REAL_SERVER = "https://vault.bitwarden.com"
REAL_LOGIN = {"server": REAL_SERVER, "email": "x@example.com", "password": "not-a-password"}

## runs in a container: what a TCP connection to each argument (HOST:PORT) comes to
PROBE = """
import json, socket, sys
found = {}
for target in sys.argv[1:]:
    host, _, port = target.rpartition(":")
    try:
        socket.create_connection((host, int(port)), 5).close()
        found[target] = "connected"
    except socket.gaierror:
        found[target] = "no name"
    except OSError:
        found[target] = "no route"
print(json.dumps(found))
"""

## runs in the controller: the pool's counts, asked the way the demo gateway asks
STATUS = """
import urllib.request
token = open("/secrets/controller-token").read().strip()
request = urllib.request.Request(
    "http://127.0.0.1:8100/status", headers={"Authorization": "Bearer " + token}
)
print(urllib.request.urlopen(request, timeout=10).read().decode())
"""

## Taking a vault can start a refill. Run this second bw in the demo container so the
## controller only needs memory for the builder's bw.
TRASH = """
import asyncio, json, os, urllib.request
from pathlib import Path
from bwtidy_demo.controller import BwCli

def call(path, body=None):
    token = open("/secrets/controller-token").read().strip()
    request = urllib.request.Request(
        os.environ["DEMO_CONTROLLER_URL"] + path,
        data=json.dumps(body or {}).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        method="POST",
    )
    return urllib.request.urlopen(request, timeout=30).read().decode()

async def trash(vault):
    cli = BwCli(Path("/dev/null"), Path("/secrets/ca.crt"))
    async with cli._home() as home:
        env = cli._env(home, DEMO_PASSWORD=vault["password"])
        await cli._run("config server", ["config", "server", vault["server"]], env)
        login = ["login", vault["email"], "--passwordenv", "DEMO_PASSWORD"]
        await cli._run("login", login, env)
        unlock = ["unlock", "--passwordenv", "DEMO_PASSWORD", "--raw"]
        env = cli._env(home, BW_SESSION=(await cli._run("unlock", unlock, env)).strip())
        items = json.loads(await cli._run("list", ["list", "items", "--trash"], env))
    return sorted(item["name"] for item in items)

vault = json.loads(call("/take"))
try:
    print(json.dumps(asyncio.run(trash(vault))))
finally:
    call("/release", {"email": vault["email"]})
"""

## runs in the demo container: every row of the usage stats as SQL
DUMP = """
import sqlite3
conn = sqlite3.connect("file:/stats/stats.db?mode=ro", uri=True)
print("\\n".join(conn.iterdump()))
"""
## the shape of a vault's master password (the controller's secrets.token_urlsafe(24)) with an
## upper case letter or a digit, which neither a vault id nor an operation has
VAULT_PASSWORD = re.compile(r"(?<![\w-])(?=[\w-]*[A-Z0-9])[\w-]{32}(?![\w-])")

## runs in the controller: whether Vaultwarden has a user for each argument, by its admin API
USERS = """
import asyncio, json, sys
from pathlib import Path
from bwtidy_demo import init, vaultwarden

async def main():
    secrets = Path("/secrets")
    token = (secrets / init.ADMIN_TOKEN).read_text().strip()
    ca = secrets / init.CA_CERT
    async with vaultwarden.AdminSession("https://vaultwarden", token, ca_file=ca) as admin:
        found = {email: await admin.user_id(email) is not None for email in sys.argv[1:]}
    print(json.dumps(found))

asyncio.run(main())
"""


## runs in the controller: the command, uids and gids of every process of the container
PROCESSES = """
import json, pathlib
found = []
for entry in pathlib.Path("/proc").iterdir():
    if not entry.name.isdigit():
        continue
    try:
        status = (entry / "status").read_text()
        command = (entry / "cmdline").read_bytes().replace(b"\\0", b" ").decode()
    except OSError:
        continue
    fields = dict(line.split(":", 1) for line in status.splitlines() if ":" in line)
    found.append({
        "command": command.strip(),
        "uid": fields["Uid"].split(),
        "gid": fields["Gid"].split(),
    })
print(json.dumps(found))
"""


def stack(*args: str, env: dict[str, str] | None = None, check: bool = True) -> str:
    """scripts/demo-stack ARGS, what it printed."""
    result = subprocess.run(
        [str(DEMO_STACK), *args], capture_output=True, text=True, env=env, timeout=600, check=False
    )
    if check and result.returncode != 0:
        raise AssertionError(f"demo-stack {' '.join(args[:3])} failed:\n{result.stderr[-2000:]}")
    return result.stdout


def in_container(service: str, *command: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(DEMO_STACK), "compose", "exec", "-T", service, *command],
        capture_output=True,
        text=True,
        timeout=120,
        check=check,
    )


def python_in(service: str, code: str, *args: str) -> str:
    return in_container(service, "python3", "-c", code, *args).stdout


def docker(*args: str) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, check=True)
    return result.stdout.strip()


def container(service: str) -> str:
    return stack("compose", "ps", "--all", "--quiet", service).strip()


def status() -> dict[str, int]:
    return json.loads(python_in("controller", STATUS))


def wait_status(wanted: Callable[[dict[str, int]], bool], timeout: float = POOL_TIMEOUT) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        counts = status()
        if wanted(counts):
            return counts
        assert time.monotonic() < deadline, f"the pool did not get there: {counts}"
        time.sleep(1)


def users(*emails: str) -> dict[str, bool]:
    return json.loads(python_in("controller", USERS, *emails))


def account_dirs() -> list[str]:
    """Entries at HOST/EMAIL depth, excluding the gateway's worker socket tree."""
    listing = in_container(
        "demo",
        "find",
        ACCOUNTS,
        "-mindepth",
        "2",
        "-maxdepth",
        "2",
        "!",
        "-path",
        f"{ACCOUNTS}/.run/*",
    ).stdout
    return sorted(line.removeprefix(ACCOUNTS + "/") for line in listing.splitlines())


def hosts() -> list[str]:
    return sorted(in_container("demo", "ls", ACCOUNTS).stdout.split())


def browser() -> httpx.Client:
    """A client that keeps cookies and follows no redirect, like one tab of a browser."""
    return httpx.Client(base_url=URL, follow_redirects=False, timeout=REQUEST_TIMEOUT)


@dataclass(eq=False)
class Visitor:
    client: httpx.Client
    email: str

    @property
    def id(self) -> str:
        return self.email.partition("@")[0]

    def end(self) -> httpx.Response:
        if self in LIVE:
            LIVE.remove(self)
        return self.client.post("/demo/end")


## the module fixture visitors with a demo running. A session ends two minutes after its tab's
## last heartbeat, so every test starts with one from each, as their open tabs would send.
LIVE: list[Visitor] = []


@pytest.fixture(autouse=True)
def heartbeats() -> None:
    for visitor in LIVE:
        assert visitor.client.post("/api/session/heartbeat").status_code == 204


def assert_accounts(*visitors: Visitor, warm: int = WARM) -> None:
    """The account directories are exactly the visitors' and those of `warm` warm sessions.

    A warm session's directory is made in the background, so this waits for it. A directory
    left by an ended demo or made by a refused request is one too many and fails.
    """
    expected = {f"vaultwarden/{visitor.email}" for visitor in visitors}
    deadline = time.monotonic() + POOL_TIMEOUT
    while True:
        found = set(account_dirs())
        if expected <= found and len(found - expected) == warm:
            return
        assert time.monotonic() < deadline, (sorted(found), sorted(expected), warm)
        time.sleep(1)


def accept_cookies(client: httpx.Client) -> None:
    response = client.post("/demo/consent")
    assert response.status_code == 303
    assert response.headers["location"] == "/demo"
    assert client.cookies[CONSENT_COOKIE] == CONSENT_ACCEPTED


def start(client: httpx.Client) -> Visitor:
    accept_cookies(client)
    ## the warm session may hold the one ready vault, so the start itself waits for one
    deadline = time.monotonic() + POOL_TIMEOUT
    while (response := client.post("/demo/start")).headers.get("location") == "/demo?note=free":
        assert time.monotonic() < deadline, "no demo vault got free"
        time.sleep(START_RETRY)
    assert response.status_code == 303, response.text
    assert response.headers["location"] == "/"
    return Visitor(client, client.get("/api/session").json()["bwLogin"]["email"])


@pytest.fixture(scope="module")
def first() -> Iterator[Visitor]:
    with browser() as client:
        visitor = start(client)
        LIVE.append(visitor)
        yield visitor
        visitor.end()


@pytest.fixture(scope="module")
def second(first: Visitor) -> Iterator[Visitor]:
    with browser() as client:
        visitor = start(client)
        LIVE.append(visitor)
        yield visitor
        visitor.end()


def fixture_names() -> set[str]:
    fixture = json.loads((ROOT / "dev" / "fixture-personal.json").read_text())
    return {item["name"] for item in fixture["items"]}


def fixture_extras() -> dict:
    """What the controller adds after the import: attachments by file name and the trash."""
    return json.loads((ROOT / "dev" / "fixture-personal-extras.json").read_text())


def fixture_secrets() -> set[str]:
    """The fixture's passwords and hidden fields, those long enough to mean something."""
    fixture = json.loads((ROOT / "dev" / "fixture-personal.json").read_text())
    found = {(item.get("login") or {}).get("password") or "" for item in fixture["items"]}
    found |= {
        field.get("value") or ""
        for item in fixture["items"]
        for field in item.get("fields") or []
        if field.get("type") == 1
    }
    return {value for value in found if len(value) >= 8}


def raw(method: str, path: str, headers: dict[str, str], body: bytes = b"") -> tuple[int, str]:
    """A request with the path as it is written: an HTTP client would resolve its dot segments."""
    address = urlsplit(URL)
    connection = http.client.HTTPConnection(address.hostname or "", address.port, timeout=30)
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.read().decode()
    finally:
        connection.close()


def read_answer(replies: BinaryIO) -> tuple[bytes, dict[str, str]]:
    """The status line and the headers of one answer on a raw connection, its body skipped."""
    status = replies.readline()
    headers = {}
    while (line := replies.readline()) not in (b"\r\n", b""):
        name, _, value = line.decode().partition(":")
        headers[name.strip().lower()] = value.strip()
    replies.read(int(headers.get("content-length", "0")))
    return status, headers


## --- the networks


def test_only_the_edge_is_on_a_network_with_a_route_out():
    internal = {
        name: docker("network", "inspect", f"{PROJECT}_{name}", "--format", "{{.Internal}}")
        for name in ("back", "front", "public")
    }
    assert internal == {"back": "true", "front": "true", "public": "false"}
    networks = {
        service: sorted(
            json.loads(
                docker(
                    "inspect", container(service), "--format", "{{json .NetworkSettings.Networks}}"
                )
            )
        )
        for service in ("vaultwarden", "controller", "demo", "edge")
    }
    assert networks == {
        "vaultwarden": [f"{PROJECT}_back"],
        "controller": [f"{PROJECT}_back"],
        "demo": [f"{PROJECT}_back", f"{PROJECT}_front"],
        "edge": [f"{PROJECT}_front", f"{PROJECT}_public"],
    }
    assert docker("inspect", container("init"), "--format", "{{.HostConfig.NetworkMode}}") == "none"


def test_only_the_edge_publishes_a_port():
    published = {
        service: docker(
            "inspect", container(service), "--format", "{{json .HostConfig.PortBindings}}"
        )
        for service in ("vaultwarden", "controller", "demo", "edge")
    }
    assert published.pop("edge") != "{}"
    assert set(published.values()) == {"{}"}


@pytest.mark.parametrize("service", ["demo", "controller"])
def test_a_bwtidy_container_reaches_vaultwarden_and_nothing_outside(service: str):
    found = json.loads(python_in(service, PROBE, "vaultwarden:443", *OUTSIDE))
    ## the probe itself works: the one server of the stack answers
    assert found.pop("vaultwarden:443") == "connected"
    assert "connected" not in found.values(), found
    assert set(found) == set(OUTSIDE)


def test_a_worker_uid_reaches_nothing_outside_either(first: Visitor):
    ## the workers run as their account's uid, in the demo container's network
    owner = in_container("demo", "stat", "-c", "%u", f"{ACCOUNTS}/vaultwarden/{first.email}")
    uid = owner.stdout.strip()
    assert int(uid) >= 70000
    as_worker = ["setpriv", f"--reuid={uid}", f"--regid={uid}", "--clear-groups"]
    probe = in_container("demo", *as_worker, "python3", "-c", PROBE, "vaultwarden:443", *OUTSIDE)
    found = json.loads(probe.stdout)
    assert found.pop("vaultwarden:443") == "connected"
    assert "connected" not in found.values(), found


def test_vaultwarden_reaches_nothing_outside():
    alive = ["curl", "--silent", "--insecure", "--max-time", "5", "https://127.0.0.1/alive"]
    assert in_container("vaultwarden", *alive).returncode == 0
    for target in ("https://1.1.1.1", "https://vault.bitwarden.com", "https://api.github.com"):
        out = ["curl", "--silent", "--max-time", "5", "--output", "/dev/null", target]
        assert in_container("vaultwarden", *out, check=False).returncode != 0, target


def test_the_edge_reaches_the_demo_but_neither_vaultwarden_nor_the_controller():
    def reaches(host: str, port: int) -> bool:
        command = ["nc", "-z", "-w", "3", host, str(port)]
        return in_container("edge", *command, check=False).returncode == 0

    def address(service: str) -> str:
        template = f'{{{{(index .NetworkSettings.Networks "{PROJECT}_back").IPAddress}}}}'
        return docker("inspect", container(service), "--format", template)

    assert reaches("demo", 8000)
    assert not reaches("vaultwarden", 443)
    assert not reaches("controller", 8100)
    ## nor by address, without the name
    assert not reaches(address("vaultwarden"), 443)
    assert not reaches(address("controller"), 8100)


## --- the controller's user


def test_the_controller_runs_as_its_own_user():
    user = docker("inspect", container("controller"), "--format", "{{.Config.User}}")
    assert user == f"{CONTROLLER}:{CONTROLLER}"
    processes = json.loads(python_in("controller", PROCESSES))
    assert [p for p in processes if "bwtidy-demo-controller" in p["command"]], processes
    for process in processes:
        ## real, effective, saved and file system ids
        assert process["uid"] == [CONTROLLER] * 4, process
        assert process["gid"] == [CONTROLLER] * 4, process


SECRETS = {
    "vaultwarden-admin-token": f"0 {CONTROLLER} 640",
    "controller-token": f"0 {CONTROLLER} 640",
    "vaultwarden.key": "0 0 600",
    "vaultwarden.crt": "0 0 644",
    "ca.crt": "0 0 644",
}


def owners(service: str, *paths: str) -> dict[str, str]:
    """Owner, group and mode of each path, as stat sees them in service."""
    listing = in_container(service, "stat", "-c", "%n %u %g %a", *paths).stdout
    return {name: rest for name, _, rest in (line.partition(" ") for line in listing.splitlines())}


def test_the_secrets_have_their_owners_groups_and_modes():
    paths = [f"/secrets/{name}" for name in SECRETS]
    assert owners("controller", "/secrets", *paths) == {
        "/secrets": "0 0 755",
        **{f"/secrets/{name}": found for name, found in SECRETS.items()},
    }
    ## the directory keeps the ledger to the controller, whatever mode its file has
    ledger = owners("controller", "/ledger", "/ledger/ids")
    assert ledger["/ledger"] == f"{CONTROLLER} {CONTROLLER} 700"
    assert ledger["/ledger/ids"].startswith(f"{CONTROLLER} {CONTROLLER} ")


def test_the_controller_reads_its_secrets_and_not_the_servers_key():
    for name in ("vaultwarden-admin-token", "controller-token", "ca.crt"):
        assert in_container("controller", "cat", f"/secrets/{name}").stdout, name
    assert in_container("controller", "cat", "/secrets/vaultwarden.key", check=False).returncode
    assert in_container("controller", "touch", "/secrets/x", check=False).returncode


def test_a_worker_uid_reads_the_certificates_and_no_token():
    as_worker = ["setpriv", f"--reuid={WORKER}", f"--regid={WORKER}", "--clear-groups", "cat"]
    for name in ("vaultwarden-admin-token", "controller-token", "vaultwarden.key"):
        read = in_container("demo", *as_worker, f"/secrets/{name}", check=False)
        assert read.returncode != 0, name
        assert read.stdout == "", name
    assert "BEGIN CERTIFICATE" in in_container("demo", *as_worker, "/secrets/ca.crt").stdout


## --- a visitor's demo


def test_the_front_page_sends_a_new_visitor_to_the_start_page():
    with browser() as client:
        for path in ("/", "/index.html"):
            response = client.get(path)
            assert response.status_code == 303
            assert response.headers["location"] == "/demo"
        page = client.get("/demo")
        assert page.status_code == 200
        assert 'action="/demo/consent"' in page.text
        assert "Start demo" not in page.text
        assert client.post("/demo/start").status_code == 403
        declined = client.get("/demo?note=declined")
        assert "bwtidy cannot log you in without cookies." in declined.text
        assert not client.cookies
        accept_cookies(client)
        page = client.get("/demo")
        assert "Start demo" in page.text
        assert 'action="/demo/start"' in page.text
    ## No credential field anywhere: the one input is the start's one-time id.
    assert page.text.lower().count("<input") == 1
    assert re.search(
        r'<input type="hidden" name="start_id" value="[A-Za-z0-9_-]{16,64}" />', page.text
    )
    assert "<textarea" not in page.text.lower()


def test_robots_are_asked_to_stay_away():
    robots = "noindex, nofollow, noarchive"
    with browser() as client:
        response = client.get("/robots.txt")
        assert response.status_code == 200
        assert response.text == "User-agent: *\nDisallow: /\n"
        assert response.headers["x-robots-tag"] == robots
        page = client.get("/demo")
        assert page.headers["x-robots-tag"] == robots
        assert '<meta name="robots" content="noindex, nofollow" />' in page.text
        assert client.get("/no-such-page").headers["x-robots-tag"] == robots
        api = client.get("/api/session")
        assert api.headers["x-robots-tag"] == robots


def browser_headers(response: httpx.Response) -> dict[str, list[str]]:
    names = ("content-security-policy", "x-frame-options", "x-content-type-options")
    return {name: response.headers.get_list(name) for name in names}


def test_every_answer_through_the_edge_forbids_framing_and_carries_a_policy(first: Visitor):
    app = {
        "content-security-policy": [APP_POLICY],
        "x-frame-options": ["DENY"],
        "x-content-type-options": ["nosniff"],
    }
    with browser() as client:
        for path in ("/demo", "/", "/no-such-page", "/api/session", "/demo/static/usage.js"):
            assert browser_headers(client.get(path)) == app, path
        docs = client.get("/docs/tutorial/first-cleanup/")
        assert browser_headers(docs) == {**app, "content-security-policy": [DOCS_POLICY]}
        ## the edge's own answers
        closed = {**app, "content-security-policy": ["default-src 'none'; frame-ancestors 'none'"]}
        assert browser_headers(client.get("/robots.txt")) == closed
        large = client.post("/api/session/heartbeat", content=b"x" * (2 * 1024 * 1024))
        assert large.status_code == 413
        assert browser_headers(large) == closed
    ## the frontend and a worker's answer, for a visitor with a demo
    page = first.client.get("/")
    assert page.status_code == 200
    assert browser_headers(page) == app
    assert browser_headers(first.client.get("/api/session")) == app


def test_the_docs_the_demo_serves_hold_the_demo_note():
    with browser() as client:
        page = client.get("/docs/tutorial/first-cleanup/")
    assert page.status_code == 200
    assert "data-demo-note" in page.text
    assert "Start demo" in page.text


def test_a_start_logs_the_visitor_in_with_both_cookies(first: Visitor):
    assert set(first.client.cookies) == {ACCOUNT_COOKIE, SESSION_COOKIE, CONSENT_COOKIE}
    session = first.client.get("/api/session").json()
    assert session["state"] == "unlocked"
    assert session["bwLogin"]["server"] == "https://vaultwarden"
    assert first.email.endswith("@" + DOMAIN)
    assert ID.fullmatch(first.id), first.id
    assert len(first.id.split("-")) >= 4
    page = first.client.get("/")
    assert page.status_code == 200
    assert "Never enter your own details" in page.text
    assert_accounts(first)


def test_the_grid_lists_the_seeded_items(first: Visitor):
    grid = first.client.get("/api/grid")
    assert grid.status_code == 200
    names = {row["cells"]["name"] for row in grid.json()["rows"]}
    trash = set(fixture_extras()["trash"])
    assert trash == {"Old forum account", "Expired license key"}
    assert fixture_names() - trash <= names
    assert not trash & names


def test_the_seeded_items_have_their_attachments(first: Visitor):
    rows = {row["cells"]["name"]: row for row in first.client.get("/api/grid").json()["rows"]}
    attached = {
        name: sorted(a["fileName"] for a in row.get("attachments", []))
        for name, row in rows.items()
        if row.get("attachments")
    }
    assert attached == {"Internal CA": ["ca-notes.txt"], "ThinkPad X1": ["thinkpad-recovery.txt"]}
    expected = {item: [file] for file, item in fixture_extras()["attachments"].items()}
    assert attached == expected


def test_a_seeded_vault_has_the_fixtures_trash(first: Visitor):
    as_controller = ["setpriv", f"--reuid={CONTROLLER}", f"--regid={CONTROLLER}", "--clear-groups"]
    names = in_container("demo", *as_controller, "python3", "-c", TRASH).stdout
    assert json.loads(names) == ["Expired license key", "Old forum account"]
    counts = wait_status(lambda counts: counts["ready"] >= 1 and counts["building"] == 0)
    assert counts["failed"] == 0


def mcp_items(token: str) -> list[dict]:
    async def run() -> list[dict]:
        client = httpx.AsyncClient(
            base_url=URL, headers={"Authorization": f"Bearer {token}"}, timeout=REQUEST_TIMEOUT
        )
        async with client, Client(streamable_http_client(f"{URL}/mcp", http_client=client)) as mcp:
            result = await mcp.call_tool("list_items", {})
        assert not result.is_error
        block = result.content[0]
        assert isinstance(block, TextContent)
        return json.loads(block.text)["items"]

    return asyncio.run(run())


@pytest.fixture(scope="module")
def mcp_token(first: Visitor) -> str:
    asked = datetime.now(UTC)
    ## the visitor asks for 30 days and gets one
    created = first.client.post("/api/mcp/token", json={"days": 30})
    assert created.status_code == 201
    expires = datetime.fromisoformat(created.json()["expiresAt"])
    assert expires - asked <= timedelta(days=1, minutes=1)
    assert first.client.post("/api/mcp", json={"enabled": True}).status_code == 200
    return created.json()["token"]


def test_mcp_lists_the_items_of_the_visitors_vault(mcp_token: str):
    names = {item["name"] for item in mcp_items(mcp_token)}
    trash = set(fixture_extras()["trash"])
    assert fixture_names() - trash <= names
    assert not trash & names


def test_the_stats_show_the_start_the_operation_and_the_mcp_tool(first: Visitor, mcp_token: str):
    ## the grid and list_items ran in the tests above
    deadline = time.monotonic() + STATS_TIMEOUT
    with browser() as client:
        while True:
            answer = client.get("/demo/stats.json")
            assert answer.status_code == 200
            usage = answer.json()
            done = {(op["channel"], op["operation"]) for op in usage["operations"] if op["ok"]}
            wanted = {("ui", "GET /api/grid"), ("mcp", "list_items")}
            if usage["demo"]["vaults_started"] >= 1 and wanted <= done:
                break
            assert time.monotonic() < deadline, (usage["totals"], usage["demo"]["vaults_started"])
            ## the wait is longer than a heartbeat's timeout
            for visitor in LIVE:
                assert visitor.client.post("/api/session/heartbeat").status_code == 204
            time.sleep(5)
        page = client.get("/demo").text
    assert usage["totals"]["ui_operations"] >= 1
    assert usage["totals"]["mcp_operations"] >= 1
    assert usage["capacity"], usage
    for text in (answer.text, page):
        assert first.id not in text
        assert first.email not in text
        assert mcp_token not in text
    assert "demo vaults used" in page


def test_bwtidy_stats_in_the_demo_container_prints_them(first: Visitor):
    ## the operator's command of dev/demo.md (Usage stats), after the test above saw the grid
    usage = json.loads(in_container("demo", "bwtidy", "stats", "--json").stdout)
    done = {(op["channel"], op["operation"]) for op in usage["operations"] if op["ok"]}
    assert ("ui", "GET /api/grid") in done
    text = in_container("demo", "bwtidy", "stats").stdout
    assert "GET /api/grid" in text


def test_the_stats_database_holds_no_password(first: Visitor, mcp_token: str):
    dump = python_in("demo", DUMP)
    ## the events carry the vault id, so the dump is the real one
    assert first.id in dump
    assert VAULT_PASSWORD.findall(dump) == []
    assert mcp_token not in dump
    for secret in fixture_secrets():
        assert secret not in dump
    assert set(fixture_secrets()), "the fixture has passwords to look for"


def test_mcp_without_the_token_is_refused():
    headers = {"Accept": "application/json, text/event-stream"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    with browser() as client:
        assert client.post("/mcp", headers=headers, json=body).status_code == 401
        wrong = {**headers, "Authorization": "Bearer not-a-token"}
        assert client.post("/mcp", headers=wrong, json=body).status_code == 401


## --- no way in with a real account

REFUSED_REQUESTS = [
    ("POST", "/gateway/account", {"server": REAL_SERVER, "email": "x@example.com", "create": True}),
    ("POST", "/gateway/account", {"server": REAL_SERVER, "email": "x@example.com"}),
    ("POST", "/api/bw-login", REAL_LOGIN),
    ("POST", "/api/bw-login", {**REAL_LOGIN, "server": "https://vault.bitwarden.eu"}),
    ("GET", "/api/bw-login/output", None),
    ("POST", "/api/bw-login/input", {"text": "x"}),
    ("POST", "/api/bw-login/finish", {}),
    ("DELETE", "/api/bw-login", None),
    ("POST", "/api/session", {"password": "not-a-password"}),
    ("POST", "/api/bw-logout", None),
    ("POST", "/api/account/delete", {"password": "not-a-password"}),
    ("POST", "/api/backups/earlier-password", {"password": "not-a-password"}),
    ("POST", "/api/backups/earlier-password/skip", None),
]
## the same routes spelled so that only a resolved path matches them
REFUSED_SPELLINGS = [
    ("POST", "/gateway/account/"),
    ("POST", "//gateway//account"),
    ("POST", "/gateway/./account"),
    ("POST", "/x/../gateway/account"),
    ("POST", "/gateway/%61ccount"),
    ("POST", "/api/bw-login/"),
    ("POST", "/api//bw-login"),
    ("POST", "/api/./bw-login"),
    ("POST", "/api/x/../bw-login"),
    ("POST", "/api/%62w-login"),
    ("POST", "/api/bw-login/x/../finish"),
    ("POST", "/api/./session"),
    ("POST", "/api/session/"),
    ("POST", "/api/account/./delete"),
    ("POST", "/api/bw-logout/"),
    ("POST", "/api/backups/earlier-password/"),
    ("POST", "/api/backups/./earlier-password/skip"),
]


def refused_ids(value: object) -> str | None:
    return None if isinstance(value, dict) or value is None else str(value)


@pytest.mark.parametrize(("method", "path", "body"), REFUSED_REQUESTS, ids=refused_ids)
def test_a_route_that_takes_a_login_answers_403(first: Visitor, method: str, path: str, body):
    with browser() as stranger:
        for client in (stranger, first.client):
            response = client.request(method, path, json=body)
            assert response.status_code == 403, f"{method} {path}: {response.text[:200]}"
            assert response.text == REFUSED
            assert "set-cookie" not in response.headers


@pytest.mark.parametrize(("method", "path"), REFUSED_SPELLINGS)
def test_another_spelling_of_a_refused_route_is_refused_too(first: Visitor, method: str, path: str):
    cookies = "; ".join(f"{name}={value}" for name, value in first.client.cookies.items())
    body = json.dumps(REAL_LOGIN).encode()
    for headers in ({}, {"Cookie": cookies}):
        sent = {"Content-Type": "application/json", "Host": urlsplit(URL).netloc, **headers}
        code, text = raw(method, path, sent, body)
        ## 403 from the wrapper, or the edge refusing a path it cannot make sense of: never a worker
        assert code in (400, 403), f"{method} {path}: {code} {text[:200]}"
        if code == 403:
            assert text == REFUSED


def test_the_refused_requests_reached_no_worker_and_made_no_account(first: Visitor):
    for path in ("/gateway/account", "/api/bw-login"):
        assert first.client.post(path, json=REAL_LOGIN).status_code == 403
    ## a login that went through would have made a directory for its server
    assert hosts() == ["vaultwarden"]
    assert_accounts(first)
    session = first.client.get("/api/session").json()
    assert session["state"] == "unlocked"
    assert session["bwLogin"] == {
        "loggedIn": True,
        "server": "https://vaultwarden",
        "email": first.email,
        "accountFixed": True,
    }
    logs = stack("compose", "logs", "--no-log-prefix", "demo")
    assert "Refused POST '/gateway/account'" in logs
    assert "Refused POST '/api/bw-login'" in logs
    assert "bitwarden.com" not in logs
    assert "bitwarden.eu" not in logs
    ## Vaultwarden's start banner names Bitwarden, a request to a real server would name its host
    assert ".bitwarden." not in stack("compose", "logs", "--no-log-prefix", "vaultwarden")


## --- the second visitor, the end and the cleanup


def test_a_second_visitor_gets_a_vault_of_their_own(first: Visitor, second: Visitor):
    assert second.email != first.email
    assert ID.fullmatch(second.id), second.id
    assert_accounts(first, second)
    ledger = in_container("controller", "cat", "/ledger/ids").stdout.split()
    assert {first.id, second.id} <= set(ledger)
    assert len(ledger) == len(set(ledger))
    assert users(first.email, second.email) == {first.email: True, second.email: True}
    counts = wait_status(lambda counts: counts["building"] == 0 and counts["taken"] >= 2 + WARM)
    assert counts["taken"] == 2 + WARM


def test_the_end_deletes_the_account_and_the_vaultwarden_user(
    first: Visitor, second: Visitor, mcp_token: str
):
    old = dict(first.client.cookies)
    response = first.end()
    assert response.status_code == 303
    assert response.headers["location"] == "/demo"
    assert set(first.client.cookies) == {CONSENT_COOKIE}
    assert_accounts(second)
    assert users(first.email, second.email) == {first.email: False, second.email: True}
    ## the cookies and the MCP token of the ended demo open nothing
    with httpx.Client(base_url=URL, cookies=old, timeout=REQUEST_TIMEOUT) as stale:
        assert stale.get("/").status_code == 303
        assert stale.get("/api/grid").status_code != 200
        headers = {
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {mcp_token}",
        }
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        assert stale.post("/mcp", headers=headers, json=body).status_code == 401
    ## the other visitor is untouched
    assert second.client.get("/api/session").json()["state"] == "unlocked"
    assert_accounts(second)


def test_the_pool_refills_after_the_end(second: Visitor):
    counts = wait_status(lambda counts: counts["ready"] == POOL_READY and counts["building"] == 0)
    assert counts == {"ready": POOL_READY, "taken": 1 + WARM, "building": 0, "failed": 0, "max": 6}


def test_switch_account_ends_the_demo_too(second: Visitor):
    LIVE.remove(second)
    assert second.client.delete("/gateway/account").status_code == 204
    assert f"vaultwarden/{second.email}" not in account_dirs()
    assert_accounts()
    assert users(second.email) == {second.email: False}
    counts = wait_status(lambda counts: counts["taken"] == WARM and counts["building"] == 0)
    assert counts == {"ready": POOL_READY, "taken": WARM, "building": 0, "failed": 0, "max": 6}


## --- the limits


def test_the_edge_refuses_a_large_body():
    with browser() as client:
        response = client.post("/api/session/heartbeat", content=b"x" * (2 * 1024 * 1024))
    assert response.status_code == 413


def test_the_edge_keeps_the_connection_after_an_answer_that_came_before_the_body():
    address = urlsplit(URL)
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
    head = (
        "POST /mcp HTTP/1.1\r\n"
        f"Host: {address.netloc}\r\n"
        "Accept: application/json, text/event-stream\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode()
    with socket.create_connection((address.hostname or "", address.port or 80), 30) as conn:
        replies = conn.makefile("rb")
        ## the demo refuses a request without a token by its headers alone: the body comes late
        conn.sendall(head)
        time.sleep(0.5)
        conn.sendall(body)
        status, headers = read_answer(replies)
        assert status.startswith(b"HTTP/1.1 401 "), status
        assert headers.get("connection") == "keep-alive", headers
        ## the connection the edge kept answers the next request
        conn.sendall(head + body)
        status, _ = read_answer(replies)
        assert status.startswith(b"HTTP/1.1 401 "), status


def test_the_edge_limits_mcp_requests_per_address():
    headers = {"Accept": "application/json, text/event-stream"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    with browser() as client:
        codes = [client.post("/mcp", headers=headers, json=body).status_code for _ in range(300)]
    assert set(codes) == {401, 429}, set(codes)
    ## the burst passes first
    assert codes[0] == 401


def test_the_edge_limits_starts_per_address_and_takes_no_vault():
    before = wait_status(lambda counts: counts["building"] == 0)
    accounts = account_dirs()
    ## a start from another site is refused by the wrapper and takes no vault, the edge counts it
    headers = {"Sec-Fetch-Site": "cross-site"}
    with browser() as client:
        answers = [client.post("/demo/start", headers=headers) for _ in range(20)]
        limited = [answer for answer in answers if answer.status_code == 303]
        assert limited, [answer.status_code for answer in answers]
        assert {answer.headers["location"] for answer in limited} == {"/demo?note=full"}
        assert {answer.status_code for answer in answers} <= {303, 403}
        page = client.get("/demo?note=full")
    assert NOTES["full"] in page.text
    assert status() == before
    assert account_dirs() == accounts


def test_no_controller_process_was_killed_for_memory():
    ## one_vault replaces the controller, and Docker can miss a kill of just its bw child
    events = in_container("controller", "cat", "/sys/fs/cgroup/memory.events").stdout
    assert dict(line.split() for line in events.splitlines())["oom_kill"] == "0"


## --- DEMO_MAX


@pytest.fixture
def one_vault() -> Iterator[None]:
    """The stack started again with room for one visitor, the defaults back afterwards."""
    defaults = {k: v for k, v in os.environ.items() if k not in ("DEMO_MAX", "DEMO_POOL_READY")}
    stack("up", "--no-build", env={**defaults, "DEMO_MAX": "1", "DEMO_POOL_READY": "1"})
    try:
        yield
    finally:
        stack("up", "--no-build", env=defaults)


def test_a_start_past_demo_max_gets_the_busy_note(one_vault: None):
    with browser() as one, browser() as two:
        visitor = start(one)
        assert wait_status(lambda counts: counts["taken"] == 1) == {
            "ready": 0,
            "taken": 1,
            "building": 0,
            "failed": 0,
            "max": 1,
        }
        accept_cookies(two)
        refused = two.post("/demo/start")
        assert refused.status_code == 303
        assert refused.headers["location"] == "/demo?note=full"
        assert set(two.cookies) == {CONSENT_COOKIE}
        assert NOTES["full"] in two.get("/demo?note=full").text
        assert two.get("/").headers["location"] == "/demo"
        ## the running demo is untouched, and no second account was made
        assert visitor.client.get("/api/session").json()["state"] == "unlocked"
        ## DEMO_MAX 1: the visitor holds the one slot, so nothing is warm
        assert_accounts(visitor, warm=0)
        assert visitor.end().status_code == 303
        ## its end makes room again
        later = start(two)
        assert later.email != visitor.email
        assert later.end().status_code == 303
        assert f"vaultwarden/{later.email}" not in account_dirs()
    assert_accounts()


## --- the limits of the containers (dev/demo.md, Limits and timeouts)

SERVICES = ("init", "vaultwarden", "controller", "demo", "edge")


@pytest.mark.parametrize("service", SERVICES)
def test_every_container_has_a_memory_and_a_process_limit(service: str):
    memory, swap, pids = docker(
        "inspect",
        container(service),
        "--format",
        "{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.PidsLimit}}",
    ).split()
    assert int(memory) > 0
    assert swap == memory
    assert int(pids) > 0


## after every visitor test on purpose: it looks back at every visitor of the tests above
## (only the test of older volumes comes later, since it recreates every container)
@pytest.mark.parametrize("service", SERVICES)
def test_no_container_was_killed_for_memory(service: str):
    state = docker("inspect", container(service), "--format", "{{.State.OOMKilled}}")
    assert state == "false"


## --- volumes an older version left


def test_a_stack_over_a_ledger_and_secrets_of_root_still_works():
    image = docker("inspect", container("controller"), "--format", "{{.Config.Image}}")
    before = set(in_container("controller", "cat", "/ledger/ids").stdout.split())
    as_older = (
        "chown -R 0:0 /ledger /secrets && chmod 0755 /ledger && chmod 0644 /ledger/ids"
        " && chmod 0600 /secrets/vaultwarden-admin-token /secrets/controller-token"
    )
    volumes = ["-v", f"{PROJECT}_ledger:/ledger", "-v", f"{PROJECT}_secrets:/secrets"]
    run = ["run", "--rm", "--network", "none", "--user", "0:0", "--entrypoint", "sh"]
    docker(*run, *volumes, image, "-c", as_older)
    root = docker(*run, *volumes, image, "-c", "stat -c '%u %g %a' /ledger /ledger/ids")
    assert root.split("\n") == ["0 0 755", "0 0 644"]
    stack("compose", "up", "--detach", "--wait", "--no-build", "--force-recreate")
    test_the_secrets_have_their_owners_groups_and_modes()
    test_the_controller_runs_as_its_own_user()
    wait_status(lambda counts: counts["ready"] == POOL_READY and counts["building"] == 0)
    after = set(in_container("controller", "cat", "/ledger/ids").stdout.split())
    ## the pool of the new, empty Vaultwarden has ids the controller wrote to the old ledger
    assert before < after
    assert len(after - before) >= 2
    with browser() as client:
        visitor = start(client)
        assert visitor.id in after
        assert users(visitor.email) == {visitor.email: True}
        assert visitor.end().status_code == 303
        assert users(visitor.email) == {visitor.email: False}
        assert f"vaultwarden/{visitor.email}" not in account_dirs()
    assert_accounts()


## --- a checkout with restrictive modes


def test_the_edge_starts_from_a_checkout_with_restrictive_modes(tmp_path: Path):
    ## as git leaves the files with umask 077: only their owner on the host may read them
    edge = tmp_path / "demo" / "edge"
    edge.mkdir(parents=True)
    modes = {"Dockerfile": 0o600, "default.conf.template": 0o600, "15-trusted-proxies.sh": 0o700}
    for name, mode in modes.items():
        copy = edge / name
        copy.write_bytes((ROOT / "demo" / "edge" / name).read_bytes())
        copy.chmod(mode)
    image = docker("inspect", container("edge"), "--format", "{{.Config.Image}}")
    docker("build", "--quiet", "--file", str(edge / "Dockerfile"), "--tag", image, str(tmp_path))
    stack(
        "compose", "up", "--detach", "--wait", "--no-build", "--no-deps", "--force-recreate", "edge"
    )
    files = [
        "/etc/nginx/templates/default.conf.template",
        "/docker-entrypoint.d/15-trusted-proxies.sh",
    ]
    found = in_container("edge", "stat", "-c", "%a %u %g", *files).stdout.split("\n")
    assert found[:2] == ["644 0 0", "755 0 0"]
    with browser() as client:
        assert client.get("/api/health").status_code == 200
