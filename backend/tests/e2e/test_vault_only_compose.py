"""compose.vault-only.yaml on running containers: bwtidy reaches the vault and nothing else.

docs/how-to/run.md, Reach only your vault. The test starts containers, so it runs on the host
as every e2e test does, beside the dev stack that scripts/e2e brings up. It builds the image's
target app from the worktree and starts compose.yaml with the override in a compose project of
its own, with the stack's Vaultwarden as the only vault host. An override of the test's own joins
vault-gate to the stack's network (in place of the route out a real host has) and gives bwtidy
the stack's certificate. The project, its volumes and the image go away at the end.
"""

import json
import os
import random
import re
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from devlib.stacks import env_file, free_ports, read_env, stack_number, tls_dir
from playwright.sync_api import Browser
from support.login import SERVER, open_account, seed_consent, web_login, web_login_done
from support.pages import TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
VAULT_HOST = urlsplit(SERVER).hostname or ""
## the uid of the first account's worker with the default BWTIDY_UID_BASE
WORKER_UID = "70001"
BUILD_TIMEOUT = 1800
COMMAND_TIMEOUT = 300
## another copy of the test (another worktree) may hold a network at the same time
NET_TRIES = 3
DOCKER_ENV = ("PATH", "HOME", "DOCKER_CONFIG", "DOCKER_HOST", "DOCKER_CONTEXT")
## a line of vault-gate's log: client, TLS server name, status, upstream
GATE_LINE = re.compile(r"(\S+) (\S+) (\d{3}) (\S+)")

## runs in the bwtidy container: what each way out comes to, as JSON
PROBE = """
import json, socket, ssl, urllib.request
found = {"example.com": socket.gethostbyname("example.com")}
for url in ("https://example.com/", "https://www.google.com/"):
    try:
        urllib.request.urlopen(url, timeout=10)
        found[url] = "reached"
    except Exception as error:
        found[url] = type(error).__name__
for address, port in (("1.1.1.1", 443), ("8.8.8.8", 53), ("9.9.9.9", 443)):
    try:
        socket.create_connection((address, port), 5).close()
        found[f"{address}:{port}"] = "connected"
    except OSError as error:
        found[f"{address}:{port}"] = type(error).__name__
context = ssl.create_default_context(cafile="/tls/cert.pem")
with urllib.request.urlopen("https://VAULT_HOST/alive", timeout=10, context=context) as answer:
    found["vault"] = answer.status
print(json.dumps(found))
""".replace("VAULT_HOST", VAULT_HOST)


@dataclass(frozen=True)
class VaultOnly:
    """The started project: its compose command, its page and vault-gate's address."""

    compose: list[str]
    environ: dict[str, str]
    url: str
    gate: str

    def run(self, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*self.compose, *args],
            input=stdin,
            env=self.environ,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT,
        )

    def probe(self, *user: str) -> dict[str, object]:
        result = self.run("exec", "-T", *user, "bwtidy", "python3", "-", stdin=PROBE)
        assert result.returncode == 0, result.stderr[-2000:]
        return json.loads(result.stdout)

    def gate_lines(self) -> list[tuple[str, str, str]]:
        """Each connection of vault-gate's log: its server name, its status and its upstream."""
        result = self.run("logs", "--no-log-prefix", "vault-gate")
        assert result.returncode == 0, result.stderr[-2000:]
        return [
            (match[2], match[3], match[4])
            for line in result.stdout.splitlines()
            if (match := GATE_LINE.fullmatch(line.strip()))
        ]


def run(command: list[str], timeout: float, **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, **kwargs)


@pytest.fixture(scope="module")
def vault_only() -> Iterator[VaultOnly]:
    stack = stack_number(os.environ)
    stack_project = read_env(env_file(ROOT, stack))["COMPOSE_PROJECT_NAME"]
    project = f"{stack_project}-vault-only"
    image, tag = "bwtidy-vault-only-e2e", project
    build = ["docker", "build", "--target", "app", "-t", f"{image}:{tag}", str(ROOT)]
    if os.environ.get("BWTIDY_KROKI_URL"):
        build[2:2] = ["--build-arg", f"BWTIDY_KROKI_URL={os.environ['BWTIDY_KROKI_URL']}"]
    built = run(build, BUILD_TIMEOUT)
    assert built.returncode == 0, built.stderr[-4000:]

    with tempfile.TemporaryDirectory(prefix="vault-only-") as tmp:
        config_sources = (
            ROOT / "vault-only" / "Corefile",
            ROOT / "vault-only" / "vault-gate.conf",
        )
        config_modes = {source: stat.S_IMODE(source.stat().st_mode) for source in config_sources}
        for source in config_sources:
            source.chmod(0o600)
        override = Path(tmp) / "stack.yaml"
        override.write_text(
            f"""services:
  bwtidy:
    container_name: !reset null
    environment:
      NODE_EXTRA_CA_CERTS: /tls/cert.pem
    volumes:
      - {tls_dir(ROOT, stack) / "cert.pem"}:/tls/cert.pem:ro
  vault-gate:
    networks:
      stack: {{}}
networks:
  stack:
    name: {stack_project}_default
    external: true
"""
        )
        files = ["compose.yaml", "compose.vault-only.yaml", str(override)]
        compose = ["docker", "compose", "--env-file", os.devnull, "-p", project]
        compose += [arg for name in files for arg in ("-f", str(ROOT / name))]
        port = free_ports(1)[0]
        environ = {name: os.environ[name] for name in DOCKER_ENV if name in os.environ}
        environ.update(
            BWTIDY_IMAGE=image,
            BWTIDY_VERSION=tag,
            BWTIDY_HOST_PORT=str(port),
            BWTIDY_VAULT_HOSTS=VAULT_HOST,
            BWTIDY_ALLOWED_SERVERS=SERVER,
        )
        try:
            for _ in range(NET_TRIES):
                net = f"10.213.{random.randint(48, 254)}"
                environ["BWTIDY_VAULT_NET"] = net
                started = run([*compose, "up", "-d", "--wait"], COMMAND_TIMEOUT, env=environ)
                if "overlaps" not in started.stderr:
                    break
                run([*compose, "down", "-v", "--remove-orphans"], COMMAND_TIMEOUT, env=environ)
            if started.returncode != 0:
                logs = run([*compose, "logs", "--no-log-prefix"], COMMAND_TIMEOUT, env=environ)
                status = run([*compose, "ps", "-a"], COMMAND_TIMEOUT, env=environ)
                raise AssertionError(
                    f"{started.stderr[-4000:]}\n"
                    f"{status.stdout[-4000:]}\n"
                    f"{logs.stdout[-4000:]}\n"
                    f"{logs.stderr[-4000:]}"
                )
            yield VaultOnly(compose, environ, f"http://127.0.0.1:{port}", f"{net}.3")
        finally:
            run([*compose, "down", "-v", "--remove-orphans"], COMMAND_TIMEOUT, env=environ)
            run(["docker", "image", "rm", f"{image}:{tag}"], COMMAND_TIMEOUT)
            for source, mode in config_modes.items():
                source.chmod(mode)


def test_the_dev_account_logs_in_through_vault_gate(vault_only: VaultOnly, browser: Browser):
    """The gateway takes the server of BWTIDY_ALLOWED_SERVERS, bw logs in and the grid loads."""
    context = browser.new_context(base_url=vault_only.url)
    context.set_default_timeout(TIMEOUT)
    seed_consent(context, vault_only.url)
    try:
        page = context.new_page()
        page.goto("/")
        open_account(page)
        web_login(page)
        assert web_login_done(page), "the web login failed"
    finally:
        context.close()


@pytest.mark.parametrize("user", [[], ["--user", WORKER_UID]], ids=["gateway", "worker-uid"])
def test_bwtidy_reaches_the_vault_host_and_nothing_else(vault_only: VaultOnly, user: list[str]):
    found = vault_only.probe(*user)
    assert found.pop("vault") == 200
    assert found.pop("example.com") == vault_only.gate
    assert "reached" not in found.values(), found
    assert "connected" not in found.values(), found


def test_vault_gate_passed_on_only_the_vault_host(vault_only: VaultOnly):
    vault_only.probe()
    lines = vault_only.gate_lines()
    passed = {name for name, _, upstream in lines if upstream != "-" and name != "-"}
    closed = {name for name, status, upstream in lines if upstream == "-" and status == "500"}
    assert passed == {VAULT_HOST}, lines
    assert {"example.com", "www.google.com"} <= closed, lines
