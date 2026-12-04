import os
import ssl
import stat
from collections.abc import Generator
from contextlib import contextmanager

from devlib import compose
from devlib.stacks import Stack


@contextmanager
def umask(mask: int) -> Generator[None]:
    old = os.umask(mask)
    try:
        yield
    finally:
        os.umask(old)


def mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_a_new_pair_under_a_restrictive_umask_has_a_public_certificate(tmp_path):
    stack = Stack(1, tmp_path)
    with umask(0o077):
        compose.make_cert(stack)
    assert mode(stack.cert) == 0o644
    assert mode(stack.key) == 0o600
    ## the certificate still loads as the CA that verifies Vaultwarden
    ssl.create_default_context(cafile=str(stack.cert))


def test_a_reused_pair_of_the_caller_gets_its_modes_and_keeps_its_bytes(tmp_path):
    stack = Stack(2, tmp_path)
    with umask(0o077):
        compose.make_cert(stack)
    stack.cert.chmod(0o600)
    stack.key.chmod(0o640)
    cert, key = stack.cert.read_bytes(), stack.key.read_bytes()
    with umask(0o077):
        compose.make_cert(stack)
    assert (stack.cert.read_bytes(), stack.key.read_bytes()) == (cert, key)
    assert mode(stack.cert) == 0o644
    assert mode(stack.key) == 0o600


def test_set_mode_leaves_a_file_of_another_owner(tmp_path, monkeypatch):
    path = tmp_path / "cert.pem"
    path.write_text("x")
    path.chmod(0o600)
    monkeypatch.setattr(os, "getuid", lambda: path.stat().st_uid + 1)
    compose.set_mode(path, 0o644)
    assert mode(path) == 0o600
