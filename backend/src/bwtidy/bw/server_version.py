"""Which Vaultwarden release the server runs, and what bwtidy makes of it.

A Bitwarden CLI update can need a newer Vaultwarden than the one a user runs. Vaultwarden tells
its release without a login: GET /api/config names it in server.name (null on Bitwarden's own
servers), and GET /api/version answers its release as a JSON string, such as "1.37.5". The
"version" of /api/config is the Bitwarden server version Vaultwarden claims for the clients, the
same on every release, so it tells nothing here.

Both are read once per unlock from the server bw is logged in to, with the certificates bw
trusts (NODE_EXTRA_CA_CERTS besides the system's). Bitwarden's own servers are never asked.
"""

import logging
import os
import re
import ssl
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx2 as httpx

log = logging.getLogger(__name__)

type Release = tuple[int, int, int]

## The two thresholds of the Vaultwarden release (docs/how-to/run.md):
## MINIMUM is the oldest Vaultwarden that works at all. Below it bwtidy refuses every write.
## A Bitwarden CLI update that needs a newer Vaultwarden sets it, None means no minimum.
## TESTED is the Vaultwarden that compose.dev.yaml and compose.demo.yaml run, the one the tests
## use. Below it bwtidy warns and still writes. A bump of that pin may raise it
## (tests/repo/test_vaultwarden_tested.py fails while a pin is older).
MINIMUM: Release | None = None
TESTED: Release = (1, 37, 5)

## how long each request to the server may take before the check gives up on it
TIMEOUT = 5.0
## the hosts of Bitwarden's own servers, which are never asked
BITWARDEN_HOSTS = ("bitwarden.com", "bitwarden.eu")
## /api/version's answer, to which a build of a commit adds "-" and more
RELEASE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:[-+][\w.-]*)?")


@dataclass(frozen=True)
class ServerVersion:
    """What the server told: whether it is Vaultwarden and its release (None when unreadable)."""

    vaultwarden: bool
    release: Release | None = None


NOT_VAULTWARDEN = ServerVersion(vaultwarden=False)


def parse_release(text: str | None) -> Release | None:
    """The release of a version text such as "1.37.5" or "1.38.0-abc123", None for another."""
    if not text:
        return None
    match = RELEASE.fullmatch(text.strip())
    if match is None:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def spelled(release: Release) -> str:
    return ".".join(str(part) for part in release)


def warning(server: ServerVersion | None, tested: Release = TESTED) -> str | None:
    """The warning for a Vaultwarden older than tested or one whose release cannot be read."""
    if server is None or not server.vaultwarden:
        return None
    if server.release is None:
        return (
            "bwtidy could not read the version of your Vaultwarden server. It is tested with "
            f"Vaultwarden {spelled(tested)}. Changes may fail on an older server. Update the "
            "server to be safe."
        )
    if server.release >= tested:
        return None
    return (
        f"Your Vaultwarden server runs {spelled(server.release)}, older than "
        f"{spelled(tested)}, the version bwtidy is tested with. Changes may fail. Update the "
        "server to be safe."
    )


def refusal(server: ServerVersion | None, minimum: Release | None = None) -> str | None:
    """Why no write may run: a Vaultwarden known to be older than minimum, else None.

    minimum defaults to MINIMUM at call time, so a test can patch it. A release that cannot be
    read only warns (see warning).
    """
    if minimum is None:
        minimum = MINIMUM
    if minimum is None or server is None or not server.vaultwarden or server.release is None:
        return None
    if server.release >= minimum:
        return None
    return (
        f"Your Vaultwarden server runs {spelled(server.release)}. bwtidy needs "
        f"Vaultwarden {spelled(minimum)} or later to change your vault. Update the server, then "
        "try again."
    )


def bitwarden_hosted(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == own or host.endswith("." + own) for own in BITWARDEN_HOSTS)


def trusted_context() -> ssl.SSLContext:
    """The default certificates and, like bw, the file NODE_EXTRA_CA_CERTS names."""
    context = httpx.create_ssl_context()
    extra = os.environ.get("NODE_EXTRA_CA_CERTS")
    if extra:
        try:
            context.load_verify_locations(cafile=extra)
        except (OSError, ssl.SSLError) as error:
            log.warning("Could not read NODE_EXTRA_CA_CERTS for the server check: %s", error)
    return context


def _json(response: httpx.Response) -> object:
    if response.is_error:
        return None
    try:
        return response.json()
    except ValueError:
        return None


async def read_server_version(
    server_url: str | None, http: httpx.AsyncClient | None = None
) -> ServerVersion | None:
    """Ask the server at server_url which release it runs.

    None when nothing can be told: no URL, one of Bitwarden's own servers, or /api/config gives
    no answer. A server whose /api/config names Vaultwarden but whose release cannot be read is
    a ServerVersion without a release. http is for the tests.
    """
    if not server_url or bitwarden_hosted(server_url):
        return None
    base = server_url.rstrip("/")
    client = http or httpx.AsyncClient(verify=trusted_context(), timeout=TIMEOUT)
    try:
        try:
            config = _json(await client.get(f"{base}/api/config"))
        except httpx.HTTPError as error:
            log.warning("Server check: /api/config gave no answer (%s)", type(error).__name__)
            return None
        server = config.get("server") if isinstance(config, dict) else None
        name = server.get("name") if isinstance(server, dict) else None
        if name != "Vaultwarden":
            return NOT_VAULTWARDEN
        try:
            answer = _json(await client.get(f"{base}/api/version"))
        except httpx.HTTPError as error:
            log.warning("Server check: /api/version gave no answer (%s)", type(error).__name__)
            return ServerVersion(vaultwarden=True)
        release = parse_release(answer if isinstance(answer, str) else None)
        return ServerVersion(vaultwarden=True, release=release)
    finally:
        if http is None:
            await client.aclose()
