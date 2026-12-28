import ssl

import httpx2 as httpx
import pytest

from tests.support import master_password

EMAIL = "dev@bwtidy.test"
OLD = "the old test password"
NEW = "the new test password"
ITERATIONS = 1000
USER_KEY = bytes(range(64))


def test_the_token_request_carries_the_bitwarden_client_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[httpx.Request] = []
    old_key = master_password._master_key(OLD, EMAIL, ITERATIONS)
    wrapped_key = master_password._wrap(USER_KEY, master_password._stretch(old_key))

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/identity/accounts/prelogin":
            return httpx.Response(200, json={"kdf": 0, "kdfIterations": ITERATIONS})
        if request.url.path == "/identity/connect/token":
            return httpx.Response(200, json={"access_token": "test token", "Key": wrapped_key})
        if request.url.path == "/api/accounts/password":
            return httpx.Response(200)
        raise AssertionError(f"unexpected request path {request.url.path}")

    real_client = httpx.Client

    def client(**kwargs):
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    context = ssl.create_default_context()
    monkeypatch.setattr(master_password.ssl, "create_default_context", lambda cafile: context)
    monkeypatch.setattr(master_password.httpx, "Client", client)

    master_password.change_master_password(
        EMAIL,
        OLD,
        NEW,
        server="https://vaultwarden.test",
        ca_file="test-cert.pem",
    )

    assert [request.url.path for request in requests] == [
        "/identity/accounts/prelogin",
        "/identity/connect/token",
        "/api/accounts/password",
    ]
    token = requests[1]
    assert token.headers.get("Bitwarden-Client-Version") == "2026.11.1"
