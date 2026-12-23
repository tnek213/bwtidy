"""The Vaultwarden release of bw/server_version.py: reading it from the server, comparing it
with the tested version and the minimum, and the texts of the warning and the refusal."""

import asyncio
import datetime
import json
import ssl
from pathlib import Path

import httpx2 as httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

import bwtidy.bw.server_version as server_version
from bwtidy.bw.server_version import (
    MINIMUM,
    NOT_VAULTWARDEN,
    TESTED,
    ServerVersion,
    bitwarden_hosted,
    parse_release,
    read_server_version,
    refusal,
    trusted_context,
    warning,
)

SERVER = "https://vault.example"
## what Vaultwarden 1.37.5 answers on GET /api/config, shortened
VAULTWARDEN_CONFIG = {
    "version": "2026.6.0",
    "gitHash": "6ed6921c",
    "server": {"name": "Vaultwarden", "url": "https://github.com/dani-garcia/vaultwarden"},
}
## a self-hosted Bitwarden server names none
BITWARDEN_CONFIG = {"version": "2026.6.0", "server": None}


def test_the_thresholds_are_none_and_1_37_5():
    assert MINIMUM is None
    assert TESTED == (1, 37, 5)


@pytest.mark.parametrize(
    ("text", "release"),
    [
        ("1.37.5", (1, 37, 5)),
        ("1.38.0", (1, 38, 0)),
        (" 1.38.0\n", (1, 38, 0)),
        ("v1.36.10", (1, 36, 10)),
        ("1.38.0-1a2b3c4d", (1, 38, 0)),
        ("2.0.0", (2, 0, 0)),
        ("", None),
        (None, None),
        ("1.38", None),
        ("1.38.0.1", None),
        ("dev", None),
        ("2026.6.0x", None),
    ],
)
def test_parse_release(text: str | None, release: tuple[int, int, int] | None):
    assert parse_release(text) == release


def test_releases_compare_by_number_not_by_text():
    release = parse_release("1.37.10")
    assert release is not None
    assert release > (1, 37, 5)
    assert warning(ServerVersion(vaultwarden=True, release=release)) is None


@pytest.mark.parametrize("release", [(1, 37, 5), (1, 37, 6), (1, 38, 0), (2, 0, 0)])
def test_no_warning_at_the_tested_version_or_later(release: tuple[int, int, int]):
    assert warning(ServerVersion(vaultwarden=True, release=release)) is None


@pytest.mark.parametrize(("release", "spelled"), [((1, 37, 4), "1.37.4"), ((1, 32, 0), "1.32.0")])
def test_a_warning_below_the_tested_version(release: tuple[int, int, int], spelled: str):
    assert warning(ServerVersion(vaultwarden=True, release=release)) == (
        f"Your Vaultwarden server runs {spelled}, older than 1.37.5, the version bwtidy is "
        "tested with. Changes may fail. Update the server to be safe."
    )


def test_a_warning_for_a_version_that_cannot_be_read():
    text = warning(ServerVersion(vaultwarden=True))
    assert text is not None
    assert text.startswith("bwtidy could not read the version of your Vaultwarden server.")
    assert "1.37.5" in text


@pytest.mark.parametrize("server", [None, NOT_VAULTWARDEN])
def test_no_warning_without_a_vaultwarden(server: ServerVersion | None):
    assert warning(server) is None


def test_no_refusal_while_the_minimum_is_none():
    assert refusal(ServerVersion(vaultwarden=True, release=(1, 0, 0))) is None


def test_a_refusal_below_the_minimum(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(server_version, "MINIMUM", (1, 38, 0))
    assert refusal(ServerVersion(vaultwarden=True, release=(1, 37, 5))) == (
        "Your Vaultwarden server runs 1.37.5. bwtidy needs Vaultwarden 1.38.0 or later to "
        "change your vault. Update the server, then try again."
    )
    assert refusal(ServerVersion(vaultwarden=True, release=(1, 38, 0))) is None
    assert refusal(ServerVersion(vaultwarden=True, release=(1, 39, 1))) is None


@pytest.mark.parametrize("server", [None, NOT_VAULTWARDEN, ServerVersion(vaultwarden=True)])
def test_no_refusal_without_a_known_vaultwarden_release(
    monkeypatch: pytest.MonkeyPatch, server: ServerVersion | None
):
    monkeypatch.setattr(server_version, "MINIMUM", (1, 38, 0))
    assert refusal(server) is None


@pytest.mark.parametrize(
    ("url", "own"),
    [
        ("https://vault.bitwarden.com", True),
        ("https://vault.bitwarden.eu/", True),
        ("https://bitwarden.com", True),
        ("https://vault.example", False),
        ("https://bitwarden.com.example", False),
        ("https://notbitwarden.com", False),
    ],
)
def test_bitwarden_hosted(url: str, own: bool):
    assert bitwarden_hosted(url) is own


def read(url: str | None, http: httpx.AsyncClient) -> ServerVersion | None:
    return asyncio.run(read_server_version(url, http))


def mock_server(
    config: object, version: object = "1.37.5", status: int = 200
) -> tuple[httpx.AsyncClient, list[str]]:
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if request.url.path == "/api/config":
            return httpx.Response(status, content=json.dumps(config))
        if request.url.path == "/api/version":
            if isinstance(version, Exception):
                raise version
            return httpx.Response(200, content=json.dumps(version))
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(answer)), asked


def test_reads_the_release_of_a_vaultwarden():
    http, asked = mock_server(VAULTWARDEN_CONFIG, "1.37.5")
    assert read(SERVER + "/", http) == ServerVersion(True, (1, 37, 5))
    assert asked == [f"{SERVER}/api/config", f"{SERVER}/api/version"]


def test_a_bitwarden_server_is_not_vaultwarden():
    http, asked = mock_server(BITWARDEN_CONFIG)
    assert read(SERVER, http) == NOT_VAULTWARDEN
    assert asked == [f"{SERVER}/api/config"]


@pytest.mark.parametrize("url", ["https://vault.bitwarden.com", None, ""])
def test_bitwarden_s_own_servers_and_no_url_are_never_asked(url: str | None):
    http, asked = mock_server(VAULTWARDEN_CONFIG)
    assert read(url, http) is None
    assert asked == []


def test_nothing_is_told_when_the_config_gives_no_answer():
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    http = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    assert read(SERVER, http) is None


def test_an_error_answer_of_the_config_is_not_vaultwarden():
    http, _ = mock_server(VAULTWARDEN_CONFIG, status=500)
    assert read(SERVER, http) == NOT_VAULTWARDEN


@pytest.mark.parametrize("version", ["dev", "", None, 137, httpx.ReadTimeout("slow")])
def test_a_vaultwarden_whose_release_cannot_be_read(version: object):
    http, _ = mock_server(VAULTWARDEN_CONFIG, version)
    assert read(SERVER, http) == ServerVersion(vaultwarden=True)


def test_the_trusted_context_takes_node_s_extra_certificates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    pem = tmp_path / "cert.pem"
    pem.write_text(ssl.DER_cert_to_PEM_cert(_self_signed_der()))
    monkeypatch.setenv("NODE_EXTRA_CA_CERTS", str(pem))
    subjects = [cert["subject"] for cert in trusted_context().get_ca_certs()]
    assert ((("commonName", "bwtidy test"),),) in subjects


def test_an_unreadable_extra_certificate_file_is_only_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("NODE_EXTRA_CA_CERTS", str(tmp_path / "missing.pem"))
    assert isinstance(trusted_context(), ssl.SSLContext)


def _self_signed_der() -> bytes:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "bwtidy test")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.DER)
