"""Change the master password of a dev stack account the way a Bitwarden client does.

The integration tests of a changed master password call this inside the dev stack's app
container, which reaches Vaultwarden at https://vaultwarden and trusts its certificate at
/tls/cert.pem (compose.dev.yaml). The e2e tests call it on the host.

The steps, as in Vaultwarden 1.38 (src/api/identity.rs and src/api/core/accounts.rs):

- `POST /identity/accounts/prelogin` answers the account's PBKDF2 iterations.
- `POST /identity/connect/token` (grant password) with the master password hash answers the
  access token and `Key`, the user key wrapped with the stretched master key. Its
  `Bitwarden-Client-Version` header is required since Vaultwarden 1.38.
- `POST /api/accounts/password` takes the old and the new master password hash and the user key
  wrapped with the new stretched master key. Vaultwarden then refuses the other devices' tokens,
  so the CLI in the container has to log in again.

The crypto is the clients' (see demo/src/bwtidy_demo/vaultwarden.py, which registers the demo's
users the same way). No password, hash, key or token reaches an error message.
"""

import base64
import hashlib
import hmac
import os
import ssl
import uuid

import httpx2 as httpx
from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDFExpand

SERVER = "https://vaultwarden"
CA_FILE = "/tls/cert.pem"
## the clients' KdfType.PBKDF2_SHA256
KDF_PBKDF2 = 0
## the clients' DeviceType.LinuxCLI
DEVICE_TYPE = 25
## the Bitwarden CLI of the dev image
CLIENT_VERSION = "2026.11.1"
TIMEOUT = httpx.Timeout(60.0, connect=5.0)


class ChangeFailed(Exception):
    """Vaultwarden refused a step. The text names the step and the status, never a secret."""


def _master_key(password: str, email: str, iterations: int) -> bytes:
    salt = email.strip().lower().encode()
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations, 32)


def _hash(key: bytes, password: str) -> str:
    return base64.b64encode(hashlib.pbkdf2_hmac("sha256", key, password.encode(), 1, 32)).decode()


def _stretch(key: bytes) -> bytes:
    def expand(info: bytes) -> bytes:
        return HKDFExpand(algorithm=hashes.SHA256(), length=32, info=info).derive(key)

    return expand(b"enc") + expand(b"mac")


def _wrap(plain: bytes, key: bytes) -> str:
    iv = os.urandom(16)
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plain) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key[:32]), modes.CBC(iv)).encryptor()
    data = encryptor.update(padded) + encryptor.finalize()
    mac = hmac.digest(key[32:], iv + data, "sha256")
    return "2." + "|".join(base64.b64encode(part).decode() for part in (iv, data, mac))


def _unwrap(enc: str, key: bytes) -> bytes:
    kind, _, parts = enc.partition(".")
    if kind != "2":
        raise ChangeFailed("the user key is no EncString of type 2")
    iv, data, mac = (base64.b64decode(part) for part in parts.split("|"))
    if not hmac.compare_digest(mac, hmac.digest(key[32:], iv + data, "sha256")):
        raise ChangeFailed("the old master password does not open the user key")
    decryptor = Cipher(algorithms.AES(key[:32]), modes.CBC(iv)).decryptor()
    padded = decryptor.update(data) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(padded) + unpadder.finalize()


def _check(step: str, response: httpx.Response) -> None:
    if response.status_code != 200:
        raise ChangeFailed(f"{step} answered {response.status_code}")


def change_master_password(
    email: str, old: str, new: str, server: str = SERVER, ca_file: str = CA_FILE
) -> None:
    """Change the account's master password from old to new. The user key stays the same, so
    the vault's items stay readable. The e2e tests, which run on the host, pass the stack's
    published port and certificate."""
    context = ssl.create_default_context(cafile=ca_file)
    with httpx.Client(base_url=server, verify=context, timeout=TIMEOUT, trust_env=False) as client:
        prelogin = client.post("/identity/accounts/prelogin", json={"email": email})
        _check("prelogin", prelogin)
        kdf = prelogin.json()
        if kdf.get("kdf", KDF_PBKDF2) != KDF_PBKDF2:
            raise ChangeFailed("the account does not use PBKDF2")
        iterations = int(kdf["kdfIterations"])
        old_key = _master_key(old, email, iterations)
        old_hash = _hash(old_key, old)
        token = client.post(
            "/identity/connect/token",
            headers={"Bitwarden-Client-Version": CLIENT_VERSION},
            data={
                "grant_type": "password",
                "username": email,
                "password": old_hash,
                "scope": "api offline_access",
                "client_id": "cli",
                "deviceType": str(DEVICE_TYPE),
                "deviceIdentifier": str(uuid.uuid4()),
                "deviceName": "bwtidy tests",
            },
        )
        _check("token", token)
        answer = token.json()
        user_key = _unwrap(answer["Key"], _stretch(old_key))
        new_key = _master_key(new, email, iterations)
        changed = client.post(
            "/api/accounts/password",
            headers={"Authorization": f"Bearer {answer['access_token']}"},
            json={
                "masterPasswordHash": old_hash,
                "newMasterPasswordHash": _hash(new_key, new),
                "masterPasswordHint": None,
                "key": _wrap(user_key, _stretch(new_key)),
            },
        )
        _check("password change", changed)
