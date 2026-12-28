"""The session of session.py (docs/explanation/login.md, The session): the login, the
heartbeat and the timeouts, the logout, the limits of the session's end and of a login after a
lock without an answer, what a login does when the master password changed, and the one-time
migration of the plain passwords an earlier version kept in the tool note."""

import asyncio
import base64
import copy
import dataclasses
import json
import logging
import sys
import time
from collections.abc import Awaitable, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pyrage
import pytest

import bwtidy.backups.crypto as crypto
import bwtidy.vault.tool_note as tool_note_module
from bwtidy import passphrase
from bwtidy import session as session_module
from bwtidy.backups.collect import create_backup
from bwtidy.backups.crypto import decrypt_backup
from bwtidy.backups.files import BackupError
from bwtidy.bw.server_version import NOT_VAULTWARDEN, TESTED, ServerVersion
from bwtidy.config import HEARTBEAT_TIMEOUT, Policy
from bwtidy.db import BACKUP_GENERATION, HIDDEN_IDENTITY, TOOL_NOTE_ID, Database
from bwtidy.protocol import DB_FILE, REQUEST_HEADER
from bwtidy.protocol import SESSION_COOKIE as COOKIE
from bwtidy.vault.hidden import HiddenValueError
from bwtidy.vault.tool_note import has_plain_history, needs_history_clear
from tests.support import fake_bw, login_env
from tests.support.app_env import AppEnv, session_app
from tests.support.fake_bw import PASSWORD, FakeBwServe
from tests.support.login_env import (
    BOUND,
    IDLE_EXIT,
    SHORT_LIMIT,
    CliEnv,
    queue_an_edit,
    stop_answering,
)
from tests.support.quiet import assert_absent
from tests.support.sample_vault import LOGIN

## what the fake bw serve's status says about the CLI
BW_LOGIN = {"loggedIn": True, "server": "https://vaultwarden", "email": "dev@bwtidy.test"}


@pytest.fixture
def env() -> Iterator[AppEnv]:
    with session_app() as env:
        yield env


def test_login_sets_cookie_and_unlocks(env: AppEnv):
    response = env.login()
    assert response.status_code == 200
    assert response.json() == {
        "state": "unlocked",
        "mcpEnabled": False,
        "mcpToken": False,
        "bwLogin": BW_LOGIN,
    }
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=")
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Path=/" in cookie
    assert "Max-Age" not in cookie
    assert "expires" not in cookie.lower()
    token = env.client.cookies[COOKIE]
    assert len(token) >= 43
    assert env.state() == "unlocked"
    assert env.bw.unlocked
    assert env.session.password == PASSWORD
    assert env.session.session_key == env.bw.session_key
    assert env.session.session_key is not None


def test_a_failing_unlock_hook_still_sets_the_cookie(
    env: AppEnv, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    def fail() -> None:
        raise OSError("/srv/backups/secret-path")

    monkeypatch.setattr(env.keeper, "start_background_backup", fail)
    with caplog.at_level(logging.WARNING, logger="bwtidy"):
        response = env.login()
    assert response.status_code == 200
    assert response.headers["set-cookie"].startswith(f"{COOKIE}=")
    assert env.state() == "unlocked"
    warnings = [
        r.getMessage()
        for r in caplog.records
        if r.name == "bwtidy.session" and r.levelno == logging.WARNING
    ]
    assert warnings == ["Login: the on_unlocked hook failed (OSError)"]
    assert_absent("secret-path", caplog.text, "the log")


def test_login_loads_the_vault(env: AppEnv):
    env.login()
    assert env.bw.calls("POST", "/sync") == 1
    assert env.session.cache.loaded
    assert env.session.cache.folders[0]["name"] == "Work"


def test_login_waits_for_the_items_bw_serve_lists_empty_after_a_sync(env: AppEnv):
    """The real bw serve lists no items for a moment after a sync, that must not make a
    second tool note."""
    env.bw.items.append(
        {"object": "item", "id": "note-9", "type": 2, "name": "bwtidy", "fields": []}
    )
    env.bw.empty_lists_after_sync = 3
    env.login()
    ## three empty listings, the settled one, then the trash listing and the archived items
    ## outside and inside the trash on the same path
    assert env.bw.calls("GET", "/list/object/items") == 7
    assert env.bw.posted == []
    assert [i["id"] for i in env.session.cache.items] == ["note-9"]


def test_a_login_logs_its_steps_and_never_the_password(
    env: AppEnv, caplog: pytest.LogCaptureFixture
):
    with caplog.at_level(logging.INFO, logger="bwtidy"):
        assert env.login().status_code == 200
    messages = [record.getMessage() for record in caplog.records]
    steps = [message for message in messages if message.startswith("Login: ")]
    assert steps == [
        "Login: started",
        "Login: bw serve locked",
        "Login: unlocked",
        "Login: synced",
        "Login: cache loaded",
        "Login: unlock checked",
        "Login: note ensured",
        "Login: backups checked",
    ]
    assert_absent(PASSWORD, caplog.text, "the log")


def test_wrong_password_gives_401(env: AppEnv):
    response = env.login("wrong")
    assert response.status_code == 401
    assert response.json() == {"detail": "Wrong master password"}
    assert COOKIE not in env.client.cookies
    assert env.state() == "locked"


def test_no_cookie_is_locked_not_401(env: AppEnv):
    response = env.client.get("/api/session")
    assert response.status_code == 200
    assert response.json() == {
        "state": "locked",
        "mcpEnabled": False,
        "mcpToken": False,
        "bwLogin": BW_LOGIN,
    }


def test_invalid_cookie_is_locked(env: AppEnv):
    env.login()
    env.use_cookie("forged")
    assert env.state() == "locked"


def test_heartbeat_keeps_the_session_alive(env: AppEnv):
    env.login()
    for _ in range(10):
        env.clock.advance(100)
        assert env.client.post("/api/session/heartbeat").status_code == 204
        env.check_timeouts()
    assert env.state() == "unlocked"
    assert env.bw.unlocked


def test_heartbeat_without_session_gives_401(env: AppEnv):
    assert env.client.post("/api/session/heartbeat").status_code == 401


def test_121_seconds_without_heartbeat_ends_the_session(env: AppEnv):
    env.login()
    env.clock.advance(121)
    env.check_timeouts()
    assert not env.session.active
    assert not env.bw.unlocked
    assert env.session.password is None
    assert env.session.session_key is None
    assert not env.session.cache.loaded
    assert env.state() == "locked"
    assert env.client.post("/api/session/heartbeat").status_code == 401


def test_idle_for_two_hours_with_heartbeats_ends_the_session(env: AppEnv):
    env.login()
    for _ in range(7201 // 30):
        env.clock.advance(30)
        env.client.post("/api/session/heartbeat")
        env.check_timeouts()
    env.clock.advance(30)
    env.client.post("/api/session/heartbeat")
    env.check_timeouts()
    assert not env.session.active
    assert not env.bw.unlocked


def test_logout_locks(env: AppEnv):
    env.login()
    assert env.client.delete("/api/session").status_code == 204
    assert not env.bw.unlocked
    assert not env.session.active
    assert env.state() == "locked"


def test_logout_without_session_is_204(env: AppEnv):
    assert env.client.delete("/api/session").status_code == 204


def test_second_login_replaces_the_first_token(env: AppEnv):
    env.login()
    first = env.client.cookies[COOKIE]
    env.client.cookies.clear()
    env.login()
    second = env.client.cookies[COOKIE]
    assert first != second
    env.use_cookie(first)
    assert env.state() == "locked"
    env.use_cookie(second)
    assert env.state() == "unlocked"


def test_health_needs_no_session(env: AppEnv):
    assert env.client.get("/api/health").status_code == 200


def test_mcp_disabled_after_login(env: AppEnv):
    env.login()
    env.session.mcp_enabled = True
    assert env.client.get("/api/session").json()["mcpEnabled"] is True
    env.login()
    assert env.client.get("/api/session").json() == {
        "state": "unlocked",
        "mcpEnabled": False,
        "mcpToken": False,
        "bwLogin": BW_LOGIN,
    }


def test_bw_serve_down_gives_503():
    def refuse(request):
        raise httpx.ConnectError("refused")

    http = httpx.AsyncClient(
        base_url="http://127.0.0.1:8087", transport=httpx.MockTransport(refuse)
    )
    with session_app(http=http) as env:
        response = env.login()
    assert response.status_code == 503
    assert_absent(PASSWORD, response.text, "the response")


def test_restart_unlocks_again(env: AppEnv):
    env.login()
    first = env.session.session_key
    env.bw.unlocked = False
    env.call(env.session.restore_after_restart)
    assert env.bw.unlocked
    assert env.session.active
    assert env.session.session_key == env.bw.session_key != first


def test_the_heartbeat_timeout_comes_from_the_settings():
    with session_app(policy=Policy(heartbeat_timeout=300.0)) as env:
        env.login()
        env.clock.advance(299)
        env.check_timeouts()
        assert env.session.active
        env.clock.advance(1)
        env.check_timeouts()
        assert not env.session.active


def test_the_idle_timeout_comes_from_the_settings():
    with session_app(policy=Policy(idle_timeout=600.0)) as env:
        env.login()
        for _ in range(600 // 30 - 1):
            env.clock.advance(30)
            env.client.post("/api/session/heartbeat")
            env.check_timeouts()
        assert env.session.active
        env.clock.advance(30)
        env.client.post("/api/session/heartbeat")
        env.check_timeouts()
        assert not env.session.active


def record_ends(env: AppEnv) -> list[str]:
    """Stands in for the commit of the pending UI entries that runs before a session ends."""
    ends: list[str] = []

    async def before_end() -> None:
        ends.append("commit")

    env.session.hooks = dataclasses.replace(env.session.hooks, before_end=before_end)
    return ends


def test_a_wrong_password_while_a_session_runs_leaves_it_untouched(env: AppEnv):
    """A routing cookie and a guess must not end the session (docs/architecture/gateway.md)."""
    assert env.login().status_code == 200
    ends = record_ends(env)
    token = env.client.cookies[COOKIE]
    key = env.session.session_key
    locks, unlocks = env.bw.calls("POST", "/lock"), env.bw.calls("POST", "/unlock")
    env.client.cookies.clear()
    response = env.login("wrong")
    assert response.status_code == 401
    assert response.json() == {"detail": "Wrong master password"}
    assert "set-cookie" not in response.headers
    assert ends == []
    assert env.bw.calls("POST", "/lock") == locks
    assert env.bw.calls("POST", "/unlock") == unlocks
    assert env.bw.unlocked
    assert env.session.session_key == key
    env.use_cookie(token)
    assert env.state() == "unlocked"
    assert env.client.get("/api/dummy").status_code == 200


def test_the_right_password_while_a_session_runs_replaces_it(env: AppEnv):
    assert env.login().status_code == 200
    ends = record_ends(env)
    first = env.client.cookies[COOKIE]
    env.client.cookies.clear()
    assert env.login().status_code == 200
    assert ends == ["commit"]
    assert env.client.cookies[COOKIE] != first
    assert env.state() == "unlocked"
    env.use_cookie(first)
    assert env.state() == "locked"


def test_after_three_wrong_passwords_each_try_waits_longer(env: AppEnv):
    assert env.login().status_code == 200
    env.client.cookies.clear()
    for _ in range(3):
        assert env.login("wrong").status_code == 401
    for wait in (1, 2, 4):
        response = env.login("wrong")
        assert response.status_code == 429
        assert response.headers["retry-after"] == str(wait)
        assert response.json() == {"detail": f"Too many wrong passwords. Try again in {wait} s."}
        ## the right password waits too
        assert env.login().status_code == 429
        env.clock.advance(wait - 0.5)
        assert env.login("wrong").status_code == 429
        env.clock.advance(0.5)
        assert env.login("wrong").status_code == 401
    for _ in range(10):
        response = env.login("wrong")
        assert response.status_code == 429
        assert int(response.headers["retry-after"]) <= 60
        env.clock.advance(int(response.headers["retry-after"]))
        assert env.login("wrong").status_code == 401
    assert response.headers["retry-after"] == "60"


def test_the_right_password_resets_the_wait(env: AppEnv):
    assert env.login().status_code == 200
    env.client.cookies.clear()
    for _ in range(3):
        assert env.login("wrong").status_code == 401
    env.clock.advance(1)
    assert env.login().status_code == 200
    for _ in range(3):
        assert env.login("wrong").status_code == 401
    assert env.login("wrong").status_code == 429


## the master passwords of a vault whose master password changed: OLD, then BETWEEN, then
## PASSWORD, then NEWER
OLD = "the password before the change"
BETWEEN = "the password between the changes"
NEWER = "the password after the next change"

NAMES = ["20260601T120000Z.zip.age", "20261026T120000Z.zip.age"]
## newest first, as the listing answers them
NEWEST_FIRST = list(reversed(NAMES))
CORRUPT = "20200101T000000Z.zip.age"

UNLOCKED = {"state": "unlocked", "mcpEnabled": False, "mcpToken": False, "bwLogin": BW_LOGIN}
ASKED = {**UNLOCKED, "askPreviousPassword": True}
HEADERS = {REQUEST_HEADER: "1"}
KEPT_ENTRY = {"lastUsedDate": "2026-01-01T00:00:00.000Z", "password": "pin: 1234"}


def tool_note(*plain: str) -> dict:
    """The tool note. With passwords it is a note of an earlier version: the first in
    backup-password, the others in older-backup-passwords."""
    fields: list[dict[str, Any]] = [{"name": "note", "value": "keep me", "type": 0}]
    if plain:
        fields.append({"name": "backup-password", "value": plain[0], "type": 1})
    if len(plain) > 1:
        fields.append(
            {"name": "older-backup-passwords", "value": json.dumps(list(plain[1:])), "type": 1}
        )
    return {
        "id": "tool",
        "object": "item",
        "type": 2,
        "name": "bwtidy",
        "notes": json.dumps({"version": 1, "templates": [{"name": "Computer"}]}),
        "favorite": False,
        "fields": fields,
        "secureNote": {"type": 0},
        "reprompt": 1,
        "collectionIds": [],
        "passwordHistory": [],
        "attachments": [],
        "revisionDate": "2026-10-26T13:08:59.304Z",
    }


def opens_with(env: AppEnv, name: str, password: str) -> bool:
    try:
        return decrypt_backup(env.settings.backup_dir / name, password) == name.encode()
    except BackupError:
        return False


def write_backups(directory: Path, password: str, names: list[str] = NAMES) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name in names:
        (directory / name).write_bytes(passphrase.encrypt(name.encode(), password))


def old_backups(env: AppEnv) -> list[str]:
    response = env.client.get("/api/backups")
    assert response.status_code == 200
    return [b["name"] for b in response.json() if b["old"]]


def plain_fields(note: dict) -> list[str]:
    return [f["name"] for f in note["fields"] if f["name"] != "note"]


def vault_env(tmp_path: Path, note: dict, backups_under: str | None = None) -> AppEnv:
    """The app over a vault with this tool note and the backups NAMES encrypted with
    backups_under, bw serve adding a removed hidden field to the history like a client."""
    bw = FakeBwServe([note])
    bw.hidden_history = True
    backups = tmp_path / "backups"
    if backups_under is not None:
        write_backups(backups, backups_under)
    return AppEnv(tmp_path, bw=bw, fake_backups=False, backup_dir=backups)


def count_decrypts(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The scrypt passes of age from now on, as a list of one count."""
    count = [0]
    decrypt = passphrase.decrypt

    def counting(ciphertext: bytes, password: str) -> bytes:
        count[0] += 1
        return decrypt(ciphertext, password)

    monkeypatch.setattr(passphrase, "decrypt", counting)
    return count


def logout(env: AppEnv) -> None:
    assert env.client.delete("/api/session").status_code == 204


def login_with(env: AppEnv, monkeypatch: pytest.MonkeyPatch, password: str):
    monkeypatch.setattr(fake_bw, "PASSWORD", password)
    response = env.client.post("/api/session", json={"password": password})
    assert response.status_code == 200, response.text
    return response


def test_a_new_tool_note_holds_no_password(env: AppEnv):
    assert env.login().status_code == 200
    [created] = [i for i in env.bw.posted if i["name"] == "bwtidy"]
    assert created["fields"] == []
    assert env.bw.put == []


def test_a_login_with_the_same_password_writes_nothing_and_asks_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    with vault_env(tmp_path, tool_note(), backups_under=PASSWORD) as env:
        assert env.login().json() == UNLOCKED
        assert old_backups(env) == []
        logout(env)
        passes = count_decrypts(monkeypatch)
        assert env.login().json() == UNLOCKED
        assert env.session_status() == UNLOCKED
        assert old_backups(env) == []
        ## the identity for hidden values tells it, the backups are not opened again
        assert passes == [1]
        assert env.bw.put == []
        assert all(opens_with(env, name, PASSWORD) for name in NAMES)


def test_a_changed_password_asks_for_the_previous_one_until_continue_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    with vault_env(tmp_path, tool_note(), backups_under=OLD) as env:
        assert login_with(env, monkeypatch, OLD).json() == UNLOCKED
        generation = env.db.get_setting(BACKUP_GENERATION)
        logout(env)

        assert login_with(env, monkeypatch, PASSWORD).json() == ASKED
        assert env.db.get_setting(BACKUP_GENERATION) != generation
        assert env.session_status() == ASKED
        ## nothing is re-encrypted and nothing written to the note
        assert all(opens_with(env, name, OLD) for name in NAMES)
        assert env.bw.put == []
        assert old_backups(env) == NEWEST_FIRST
        logout(env)

        assert login_with(env, monkeypatch, PASSWORD).json() == ASKED
        skipped = env.client.post("/api/backups/earlier-password/skip", headers=HEADERS)
        assert skipped.status_code == 204
        assert env.session_status() == UNLOCKED
        logout(env)
        assert login_with(env, monkeypatch, PASSWORD).json() == UNLOCKED
        ## continue without it deletes nothing, the backups stay old
        assert env.backup_files() == NAMES
        assert old_backups(env) == NEWEST_FIRST
        assert all(opens_with(env, name, OLD) for name in NAMES)
        logout(env)

        ## another change asks again
        assert login_with(env, monkeypatch, NEWER).json() == ASKED


def test_two_password_changes_leave_three_generations_recoverable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    middle = "20261101T120000Z.zip.age"
    newest = "20261201T120000Z.zip.age"
    with vault_env(tmp_path, tool_note(), backups_under=OLD) as env:
        login_with(env, monkeypatch, OLD)
        logout(env)
        assert login_with(env, monkeypatch, PASSWORD).json() == ASKED
        write_backups(env.settings.backup_dir, PASSWORD, [middle])
        env.keeper.generations.record_current([middle])
        ## Later sends no request, so the first change remains pending.
        logout(env)
        assert login_with(env, monkeypatch, NEWER).json() == ASKED
        write_backups(env.settings.backup_dir, NEWER, [newest])
        env.keeper.generations.record_current([newest])
        assert old_backups(env) == [middle, *NEWEST_FIRST]

        path = "/api/backups/earlier-password"
        assert env.client.post(path, json={"password": PASSWORD}, headers=HEADERS).json() == {
            "reencrypted": 1,
            "left": 2,
        }
        assert all(opens_with(env, name, NEWER) for name in [middle, newest])
        assert all(opens_with(env, name, OLD) for name in NAMES)
        assert env.client.post(path, json={"password": OLD}, headers=HEADERS).json() == {
            "reencrypted": 2,
            "left": 0,
        }
        assert env.backup_files() == [*NAMES, middle, newest]
        assert all(opens_with(env, name, NEWER) for name in env.backup_files())


def test_the_prompt_stops_once_no_old_backup_is_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    with vault_env(tmp_path, tool_note(), backups_under=OLD) as env:
        login_with(env, monkeypatch, OLD)
        logout(env)
        assert login_with(env, monkeypatch, PASSWORD).json() == ASKED
        answer = env.client.post(
            "/api/backups/earlier-password", json={"password": OLD}, headers=HEADERS
        )
        assert answer.json() == {"reencrypted": 2, "left": 0}
        assert env.session_status() == UNLOCKED
        logout(env)
        assert login_with(env, monkeypatch, PASSWORD).json() == UNLOCKED


def test_an_upgrade_whose_backups_all_open_shows_nothing(tmp_path: Path):
    """The note of an earlier version (also one some versions older) holds the master password
    in plain: the first login removes it and finds every backup current."""
    identity = pyrage.x25519.Identity.generate()
    store_identity(tmp_path, identity, PASSWORD)
    with vault_env(tmp_path, tool_note(PASSWORD), backups_under=PASSWORD) as env:
        assert env.login().json() == UNLOCKED
        assert plain_fields(env.bw.items[0]) == []
        assert [f["name"] for f in env.bw.items[0]["fields"]] == ["note"]
        assert plain_fields(env.session.cache.items[0]) == []
        assert old_backups(env) == []
        assert env.session.hidden is not None
        assert env.session.hidden.recipient == str(identity.to_public())
        assert all(opens_with(env, name, PASSWORD) for name in NAMES)
        puts = len(env.bw.put)
        logout(env)
        assert env.login().json() == UNLOCKED
        assert len(env.bw.put) == puts


def test_the_migration_removes_the_fields_then_pushes_their_history_out(tmp_path: Path):
    """bw serve keeps the stored password history whatever a PUT sends, and adds the value of
    each hidden field the PUT removes. A throwaway field then pushes those entries out
    (docs/explanation/tool-note.md, What it holds)."""
    earlier = {"lastUsedDate": "2026-02-01T00:00:00.000Z", "password": "backup-password: x"}
    note = tool_note(PASSWORD)
    note["passwordHistory"] = [earlier, KEPT_ENTRY]
    with vault_env(tmp_path, note, backups_under=PASSWORD) as env:
        assert env.login().status_code == 200
        (_, body), *pushes = env.bw.put
        assert plain_fields(body) == []
        expected = {**note, "fields": note["fields"][:1], "passwordHistory": [KEPT_ENTRY]}
        assert {**body, "revisionDate": None} == {**expected, "revisionDate": None}
        assert pushes
        stored = env.bw.items[0]
        assert not has_plain_history(stored)
        assert not needs_history_clear(stored)
        assert stored["fields"] == note["fields"][:1]
        assert env.session.cache.items[0] == stored
        ## a second login finds nothing to clear and writes nothing
        puts = len(env.bw.put)
        logout(env)
        assert env.login().status_code == 200
        assert len(env.bw.put) == puts


def test_the_migration_names_the_backups_that_stay_old(tmp_path: Path):
    with vault_env(tmp_path, tool_note(PASSWORD), backups_under=PASSWORD) as env:
        (env.settings.backup_dir / CORRUPT).write_bytes(b"not an age file")
        write_backups(env.settings.backup_dir, OLD, [NEWEST_FIRST[0]])
        response = env.login()
        assert response.json() == {
            **UNLOCKED,
            "backupReencryption": {"done": 0, "failed": [CORRUPT, NEWEST_FIRST[0]]},
        }
        assert plain_fields(env.bw.items[0]) == []
        assert old_backups(env) == [NEWEST_FIRST[0], CORRUPT]
        assert (env.settings.backup_dir / CORRUPT).read_bytes() == b"not an age file"
        ## the report goes with the session, the next login finds nothing to migrate
        logout(env)
        assert env.session.backup_reencryption is None
        assert env.login().json() == UNLOCKED
        assert old_backups(env) == [NEWEST_FIRST[0], CORRUPT]


def test_the_migration_uses_both_plain_fields_once(tmp_path: Path):
    note = tool_note(BETWEEN, OLD)
    identity = pyrage.x25519.Identity.generate()
    store_identity(tmp_path, identity, OLD)
    with vault_env(tmp_path, note) as env:
        write_backups(env.settings.backup_dir, OLD, NAMES[:1])
        write_backups(env.settings.backup_dir, BETWEEN, NAMES[1:])
        response = env.login()
        assert response.json() == {**UNLOCKED, "backupReencryption": {"done": 2, "failed": []}}
        assert all(opens_with(env, name, PASSWORD) for name in NAMES)
        assert plain_fields(env.bw.items[0]) == []
        assert old_backups(env) == []
        hidden = env.session.hidden
        assert hidden is not None
        assert hidden.recipient == str(identity.to_public())
        assert passphrase.decrypt(stored_identity(tmp_path), PASSWORD) == str(identity).encode()


def test_the_migration_keeps_the_reprompt_on(tmp_path: Path):
    with vault_env(tmp_path, {**tool_note(OLD), "reprompt": 0}, backups_under=OLD) as env:
        response = env.login()
        assert response.json() == {**UNLOCKED, "backupReencryption": {"done": 2, "failed": []}}
        assert [body["reprompt"] for _, body in env.bw.put[:2]] == [1, 1]
        assert all(body["reprompt"] == 1 for _, body in env.bw.put)
        assert env.bw.items[0]["reprompt"] == 1
        assert env.session.cache.items[0]["reprompt"] == 1


def test_a_migration_cut_off_before_its_put_runs_again_at_the_next_login(tmp_path: Path):
    with vault_env(tmp_path, tool_note(OLD), backups_under=OLD) as env:
        env.bw.fail_at.add(("PUT", "/object/item/tool"))
        assert env.login().status_code == 502
        assert env.state() == "locked"
        assert plain_fields(env.bw.items[0]) == ["backup-password"]
        assert all(opens_with(env, name, PASSWORD) for name in NAMES)

        env.bw.fail_at.clear()
        assert env.login().json() == UNLOCKED
        assert plain_fields(env.bw.items[0]) == []
        assert old_backups(env) == []


def test_migration_retries_when_an_older_installation_changes_the_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    with vault_env(tmp_path, tool_note(OLD), backups_under=OLD) as env:
        handler = env.bw.handler

        def changed_note(request: httpx.Request) -> httpx.Response:
            if (request.method, request.url.path) == ("GET", "/object/item/tool"):
                env.bw.items[0]["fields"] = tool_note(NEWER)["fields"]
            return handler(request)

        with monkeypatch.context() as edit:
            edit.setattr(env.bw, "handler", changed_note)
            assert env.login().status_code == 409
        assert env.bw.put == []
        assert plain_fields(env.bw.items[0]) == ["backup-password"]
        assert env.login().json() == UNLOCKED
        assert old_backups(env) == []


def test_a_migration_cut_off_midway_keeps_the_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    with vault_env(tmp_path, tool_note(OLD), backups_under=OLD) as env:
        with monkeypatch.context() as cut:
            cut_after(cut, 1)
            assert env.login().json() == UNLOCKED
        assert env.bw.put == []
        assert plain_fields(env.bw.items[0]) == ["backup-password"]
        assert opens_with(env, NAMES[0], PASSWORD)
        assert opens_with(env, NAMES[1], OLD)
        logout(env)

        response = env.login()
        assert response.json() == {**UNLOCKED, "backupReencryption": {"done": 1, "failed": []}}
        assert all(opens_with(env, name, PASSWORD) for name in NAMES)
        assert plain_fields(env.bw.items[0]) == []
        assert old_backups(env) == []


def test_a_field_an_older_version_writes_again_is_migrated_again_without_a_prompt(
    tmp_path: Path,
):
    """An older bwtidy against the same vault writes the plain field again at its login."""
    with vault_env(tmp_path, tool_note(PASSWORD), backups_under=PASSWORD) as env:
        assert env.login().status_code == 200
        logout(env)
        env.bw.items[0]["fields"].append({"name": "backup-password", "value": PASSWORD, "type": 1})
        newest = "20261201T120000Z.zip.age"
        write_backups(env.settings.backup_dir, PASSWORD, [newest])
        assert env.login().json() == UNLOCKED
        assert plain_fields(env.bw.items[0]) == []
        assert env.backup_files() == [*NAMES, newest]
        assert old_backups(env) == []


def test_a_login_pushes_plain_passwords_out_of_the_history(tmp_path: Path):
    """Entries a Bitwarden client left there at an earlier change of the plain fields."""
    note = tool_note()
    note["passwordHistory"] = [
        {"lastUsedDate": "2026-02-01T00:00:00.000Z", "password": "older-backup-passwords: []"},
        KEPT_ENTRY,
    ]
    with vault_env(tmp_path, note) as env:
        assert env.login().json() == UNLOCKED
        assert env.bw.put
        assert not needs_history_clear(env.bw.items[0])
        assert env.bw.items[0]["fields"] == note["fields"]


def test_a_push_out_cut_off_midway_finishes_at_the_next_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    with vault_env(tmp_path, tool_note(PASSWORD), backups_under=PASSWORD) as env:
        with monkeypatch.context() as cut:
            cut.setattr(tool_note_module, "HISTORY_CLEAR_WRITES", 2)
            assert env.login().json() == UNLOCKED
        assert plain_fields(env.bw.items[0]) == ["bwtidy-history-clear"]
        assert has_plain_history(env.bw.items[0])
        logout(env)

        assert env.login().json() == UNLOCKED
        assert plain_fields(env.bw.items[0]) == []
        assert not needs_history_clear(env.bw.items[0])
        puts = len(env.bw.put)
        logout(env)
        assert env.login().json() == UNLOCKED
        assert len(env.bw.put) == puts


def test_a_backup_the_state_does_not_know_is_checked_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    with vault_env(tmp_path, tool_note(), backups_under=PASSWORD) as env:
        assert env.login().json() == UNLOCKED
        copied = "20261130T120000Z.zip.age"
        write_backups(env.settings.backup_dir, OLD, [copied])
        ## a copied file counts as old until a login checks it
        assert old_backups(env) == [copied]
        logout(env)
        passes = count_decrypts(monkeypatch)
        assert env.login().json() == UNLOCKED
        assert passes == [2]
        assert old_backups(env) == [copied]
        logout(env)
        assert env.login().json() == UNLOCKED
        assert passes == [3]


def test_an_equal_password_reuses_the_archived_tool_note(tmp_path: Path):
    template = {"name": "Computer", "type": 2, "coordinates": []}
    note = tool_note()
    note["notes"] = json.dumps({"version": 1, "templates": [template]})
    note["archivedDate"] = "2026-10-26T15:00:00.000Z"
    bw = FakeBwServe()
    bw.archived = [note]
    with AppEnv(tmp_path, bw=bw, fake_backups=False) as env:
        response = env.login()
        assert response.status_code == 200
        assert response.json() == UNLOCKED
        templates = env.client.get("/api/templates")
        assert templates.status_code == 200
        assert templates.json()["toolNoteId"] == "tool"
        assert templates.json()["templates"] == [template]
        assert bw.calls("POST", "/object/item") == 0
        assert len(bw.put) == 0
        assert [item["id"] for item in env.session.cache.items] == []
        assert [item["id"] for item in env.session.cache.archived] == ["tool"]


def test_the_migration_of_the_archived_tool_note(tmp_path: Path):
    note = tool_note(OLD)
    archived_date = "2026-10-26T15:00:00.000Z"
    note["archivedDate"] = archived_date
    bw = FakeBwServe()
    bw.archived = [note]
    backups = tmp_path / "backups"
    write_backups(backups, OLD)
    with AppEnv(tmp_path, bw=bw, fake_backups=False, backup_dir=backups) as env:
        response = env.login()
        assert response.status_code == 200
        assert response.json() == {**UNLOCKED, "backupReencryption": {"done": 2, "failed": []}}
        for name in NAMES:
            assert opens_with(env, name, PASSWORD)
        assert bw.calls("POST", "/object/item") == 0
        assert [item["id"] for item in bw.archived] == ["tool"]
        assert bw.archived[0]["archivedDate"] == archived_date
        assert plain_fields(bw.archived[0]) == []
        assert [item["id"] for item in env.session.cache.items] == []
        [cached] = env.session.cache.archived
        assert cached["archivedDate"] == archived_date
        assert cached["revisionDate"] == bw.archived[0]["revisionDate"]
        assert plain_fields(cached) == []


REPROMPT_LOG = "Turned on master password re-prompt for the bwtidy note"


def test_a_login_turns_on_the_reprompt_once(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    note = {**tool_note(), "reprompt": 0}
    bw = FakeBwServe([note])
    with AppEnv(tmp_path, bw=bw, fake_backups=False) as env:
        with caplog.at_level(logging.INFO, logger="bwtidy"):
            response = env.login()
        assert response.status_code == 200
        assert response.json() == UNLOCKED
        [(item_id, body)] = bw.put
        assert item_id == "tool"
        assert {**body, "revisionDate": None} == {**note, "reprompt": 1, "revisionDate": None}
        assert bw.items[0]["reprompt"] == 1
        assert env.session.cache.items[0]["reprompt"] == 1
        assert [r.getMessage() for r in caplog.records].count(REPROMPT_LOG) == 1
        ## the next login finds it on and writes nothing
        caplog.clear()
        logout(env)
        with caplog.at_level(logging.INFO, logger="bwtidy"):
            assert env.login().status_code == 200
        assert len(bw.put) == 1
        assert REPROMPT_LOG not in [r.getMessage() for r in caplog.records]


def test_a_login_fails_when_the_reprompt_write_finds_the_note_shared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    bw = FakeBwServe([{**tool_note(), "reprompt": 0}])
    listed = bw.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) == ("GET", "/object/item/tool"):
            bw.items[0]["organizationId"] = "org1"
        return listed(request)

    monkeypatch.setattr(bw, "handler", handler)
    with AppEnv(tmp_path, bw=bw, fake_backups=False) as env:
        response = env.login()
        assert response.status_code == 409
        assert response.json() == {
            "detail": "the bwtidy note is not a personal secure note any more, "
            "move it back to your personal vault"
        }
        assert bw.put == []
        assert bw.items[0]["reprompt"] == 0
        assert env.state() == "locked"


def test_a_migration_fails_when_the_note_moved_into_an_organization_meanwhile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    with vault_env(tmp_path, tool_note(OLD), backups_under=OLD) as env:
        bw = env.bw
        listed = bw.handler

        ## the cache load still lists the note as personal, the GET before the PUT finds it
        ## shared
        def handler(request: httpx.Request) -> httpx.Response:
            if (request.method, request.url.path) == ("GET", "/object/item/tool"):
                bw.items[0]["organizationId"] = "org1"
            return listed(request)

        monkeypatch.setattr(bw, "handler", handler)
        response = env.login()
        assert response.status_code == 409
        assert response.json() == {
            "detail": "the bwtidy note is not a personal secure note any more, "
            "move it back to your personal vault"
        }
        assert bw.put == []
        assert bw.items[0]["fields"] == tool_note(OLD)["fields"]
        assert env.state() == "locked"


def stored_identity(data_dir: Path) -> bytes:
    db = Database(data_dir / DB_FILE)
    try:
        stored = db.get_setting(HIDDEN_IDENTITY)
    finally:
        db.close()
    assert stored is not None
    return base64.b64decode(stored)


def store_identity(data_dir: Path, identity: pyrage.x25519.Identity, password: str) -> None:
    """The identity as an earlier version stored it: one line, encrypted with the password."""
    db = Database(data_dir / DB_FILE)
    try:
        sealed = passphrase.encrypt(str(identity).encode(), password)
        db.set_setting(HIDDEN_IDENTITY, base64.b64encode(sealed).decode())
    finally:
        db.close()


def test_the_first_unlock_creates_the_identity_and_the_next_one_reads_it(tmp_path: Path):
    with vault_env(tmp_path, tool_note()) as env:
        assert env.login().status_code == 200
        hidden = env.session.hidden
        assert hidden is not None
        first = hidden.recipient
        assert first is not None
        ciphertext = stored_identity(tmp_path)
        assert passphrase.decrypt(ciphertext, PASSWORD).startswith(b"AGE-SECRET-KEY-1")
        assert env.login().status_code == 200
        assert hidden.recipient == first
        assert stored_identity(tmp_path) == ciphertext


def test_a_changed_password_keeps_the_identity_for_an_earlier_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    identity = pyrage.x25519.Identity.generate()
    store_identity(tmp_path, identity, OLD)
    queued = pyrage.encrypt(b"hidden", [identity.to_public()], armored=True).decode()
    with vault_env(tmp_path, tool_note(), backups_under=OLD) as env:
        assert login_with(env, monkeypatch, PASSWORD).json() == ASKED
        hidden = env.session.hidden
        assert hidden is not None
        assert hidden.recipient != str(identity.to_public())
        with pytest.raises(HiddenValueError, match="earlier master password"):
            hidden.decrypt(queued)
        answer = env.client.post(
            "/api/backups/earlier-password", json={"password": OLD}, headers=HEADERS
        )
        assert answer.json() == {"reencrypted": 2, "left": 0}
        assert hidden.decrypt(queued) == "hidden"
        logout(env)
        login_with(env, monkeypatch, PASSWORD)
        assert hidden.decrypt(queued) == "hidden"


def test_an_earlier_password_recovers_a_kept_identity_without_old_backups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    identity = pyrage.x25519.Identity.generate()
    store_identity(tmp_path, identity, OLD)
    queued = pyrage.encrypt(b"hidden", [identity.to_public()], armored=True).decode()
    with vault_env(tmp_path, tool_note()) as env:
        ## no old backup, so the login asks for nothing
        assert login_with(env, monkeypatch, PASSWORD).json() == UNLOCKED
        hidden = env.session.hidden
        assert hidden is not None
        assert hidden.waits_for_earlier(queued)
        wrong = env.client.post(
            "/api/backups/earlier-password", json={"password": "not it"}, headers=HEADERS
        )
        assert wrong.status_code == 422
        refused = env.client.post("/api/backups/earlier-password", json={"password": OLD})
        assert refused.status_code == 403
        answer = env.client.post(
            "/api/backups/earlier-password", json={"password": OLD}, headers=HEADERS
        )
        assert answer.status_code == 200, answer.text
        assert answer.json() == {"reencrypted": 0, "left": 0}
        assert not hidden.waits_for_earlier(queued)
        assert hidden.decrypt(queued) == "hidden"
        assert OLD not in answer.text


## a re-encryption is cut off after this many files, like a full disk
def cut_after(monkeypatch: pytest.MonkeyPatch, files: int) -> None:
    write = crypto.write_encrypted
    written = 0

    def write_one(directory: Path, name: str, plaintext: bytes, password: str) -> Path:
        nonlocal written
        written += 1
        if written > files:
            raise BackupError("write", "No space left on device")
        return write(directory, name, plaintext, password)

    monkeypatch.setattr(crypto, "write_encrypted", write_one)


def bounded(work: Callable[[], Awaitable[Any]]) -> Callable[[], Awaitable[Any]]:
    async def run() -> Any:
        return await asyncio.wait_for(work(), BOUND)

    return run


@pytest.fixture
def with_login(tmp_path: Path) -> Iterator[CliEnv]:
    for env in login_env.make_env(tmp_path, exit_after_session=True, idle_exit=IDLE_EXIT):
        env.bw.items = [copy.deepcopy(LOGIN)]
        assert env.login().status_code == 200
        yield env
        if env.bw.answering is not None:
            env.call(env.bw.answering.set)


@pytest.mark.usefixtures("short_limits")
def test_a_session_end_whose_commit_gets_no_answer_gives_up_and_the_worker_exits(
    with_login: CliEnv, caplog: pytest.LogCaptureFixture
):
    env = with_login
    caplog.set_level(logging.INFO)
    entry_id = queue_an_edit(env)
    stop_answering(env)
    env.clock.advance(HEARTBEAT_TIMEOUT + 1)
    env.call(bounded(env.app.state.bw.session.check_timeouts))
    assert env.exits == [True]
    assert not env.app.state.bw.session.active
    assert env.app.state.bw.queue.pending_ui_ids() == [entry_id]
    messages = [record.getMessage() for record in caplog.records]
    assert "Session end: started, timeout" in messages
    assert any(m.startswith("Session end: commit given up after") for m in messages)
    assert any(m.startswith("Locking bw serve gave no answer") for m in messages)
    assert "The session ended, exit requested" in messages
    assert_absent("someone-else", caplog.text, "the log")


@pytest.mark.usefixtures("short_limits")
def test_a_logout_whose_lock_gets_no_answer_still_ends_the_session_and_exits(with_login: CliEnv):
    env = with_login
    answering = stop_answering(env)
    with ThreadPoolExecutor(max_workers=1) as pool:
        logout = pool.submit(env.client.delete, "/api/session")
        try:
            assert logout.result(BOUND).status_code == 204
        finally:
            if not logout.done():
                env.call(answering.set)
    assert env.exits == [True]
    assert not env.app.state.bw.session.active


SLOW_BW = """#!{python}
import io, signal, sys, time, zipfile
from pathlib import Path

marks = Path({marks!r})


def mark(text):
    with marks.open("a") as file:
        file.write(text + "\\n")


def term(signum, frame):
    mark("SIGTERM")
    sys.exit(143)


signal.signal(signal.SIGTERM, term)
if "export" in sys.argv:
    mark("export started")
    time.sleep({seconds})
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("data.json", "{{}}")
    mark("export ended")
    sys.stdout.buffer.write(buffer.getvalue())
else:
    print("[]")
"""


def write_slow_bw(tmp_path: Path, marks: Path, seconds: float) -> Path:
    """A bw whose export takes its time and notes in marks when it starts, ends or gets SIGTERM."""
    path = tmp_path / "slow-bw"
    path.write_text(SLOW_BW.format(python=sys.executable, marks=str(marks), seconds=seconds))
    path.chmod(0o755)
    return path


def read_marks(marks: Path) -> str:
    return marks.read_text() if marks.exists() else ""


def start_a_slow_backup(env: CliEnv, tmp_path: Path, seconds: float) -> Path:
    """Start a background backup whose bw export runs seconds, answer its marks file once the
    export runs."""
    marks = tmp_path / "marks"
    keeper = env.app.state.bw.backups
    keeper.bw_bin = str(write_slow_bw(tmp_path, marks, seconds))
    keeper.backup = create_backup
    env.call(keeper.start_background_backup)
    deadline = time.monotonic() + BOUND
    while "export started" not in read_marks(marks) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert "export started" in read_marks(marks)
    return marks


def test_a_session_end_waits_for_the_background_backups_bw_and_sends_it_no_sigterm(
    with_login: CliEnv,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    """A bw cut off in its write can leave the CLI's lock file behind, which holds up the next
    POST /lock for 10 s."""
    env = with_login
    caplog.set_level(logging.INFO)
    marks_at_lock: list[str] = []
    handle = env.bw.handler
    marks = start_a_slow_backup(env, tmp_path, seconds=1.0)

    def note_the_lock(request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) == ("POST", "/lock"):
            marks_at_lock.append(read_marks(marks))
        return handle(request)

    monkeypatch.setattr(env.bw, "handler", note_the_lock)

    assert env.client.delete("/api/session").status_code == 204

    assert "SIGTERM" not in read_marks(marks)
    assert "export ended" in read_marks(marks)
    ## the lock came only once that bw had ended
    assert ["export ended" in text for text in marks_at_lock] == [True]
    messages = [record.getMessage() for record in caplog.records]
    assert "Background backup stopped between its steps, before the trash listing" in messages
    assert any(m.startswith("Session end: background backup ended, waited") for m in messages)
    assert "Background backup cancelled" not in messages
    assert env.exits == [True]


@pytest.mark.timing
def test_a_session_end_cancels_a_background_backup_still_running_after_the_limit(
    with_login: CliEnv,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setattr(session_module, "BACKUP_STOP_LIMIT", SHORT_LIMIT, raising=False)
    env = with_login
    caplog.set_level(logging.INFO)
    marks = start_a_slow_backup(env, tmp_path, seconds=BOUND * 3)
    started = time.monotonic()

    assert env.client.delete("/api/session").status_code == 204

    assert time.monotonic() - started < BOUND
    assert env.exits == [True]
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        m.startswith("Session end: the background backup did not end within") for m in messages
    )
    assert "Background backup cancelled" in messages
    deadline = time.monotonic() + BOUND
    while "SIGTERM" not in read_marks(marks) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert "SIGTERM" in read_marks(marks)


def last(env: CliEnv, request: tuple[str, str]) -> int:
    """The index of bw serve's last such request (a late lock counts when it lands)."""
    return len(env.bw.requests) - 1 - env.bw.requests[::-1].index(request)


@pytest.mark.usefixtures("short_limits")
def test_a_login_after_a_lock_without_an_answer_unlocks_once_that_lock_landed(
    with_login: CliEnv, caplog: pytest.LogCaptureFixture
):
    """bw serve still runs a lock the session's end gave up on, and it must not land right
    after the new login's unlock and lock the vault again."""
    env = with_login
    caplog.set_level(logging.INFO)
    env.bw.lock_delay = SHORT_LIMIT * 3

    assert env.login().status_code == 200

    assert last(env, ("POST", "/lock")) < last(env, ("POST", "/unlock"))
    ## no lock is left that could still land
    time.sleep(env.bw.lock_delay)
    assert env.bw.unlocked
    assert env.client.get("/api/grid").status_code == 200
    messages = [record.getMessage() for record in caplog.records]
    assert any(m.startswith("Locking bw serve gave no answer") for m in messages)
    assert any(m.startswith("Login: the lock of bw serve ended, waited") for m in messages)


@pytest.mark.usefixtures("short_limits")
def test_a_login_unlocks_nothing_while_a_lock_without_an_answer_can_still_land(
    with_login: CliEnv, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(session_module, "LATE_LOCK_LIMIT", SHORT_LIMIT, raising=False)
    env = with_login
    env.bw.lock_delay = SHORT_LIMIT * 4
    unlocks = env.bw.calls("POST", "/unlock")

    response = env.login()

    assert response.status_code == 503
    assert response.json()["detail"] == "bw serve has not finished locking the vault, try again"
    assert env.bw.calls("POST", "/unlock") == unlocks
    assert not env.app.state.bw.session.active
    ## once that lock landed, the next login unlocks
    time.sleep(env.bw.lock_delay)
    env.bw.lock_delay = 0.0
    assert env.login().status_code == 200
    assert env.bw.unlocked


def test_a_login_whose_vault_locks_again_during_the_cache_load_fails(
    with_login: CliEnv, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """A lock that lands during the cache load must not leave a session that answers 200 on a
    locked bw serve."""
    env = with_login
    caplog.set_level(logging.INFO)
    session = env.app.state.bw.session
    load = session.cache.load

    async def load_then_lock() -> None:
        await load()
        env.bw.unlocked = False

    monkeypatch.setattr(session.cache, "load", load_then_lock)

    response = env.login()

    assert response.status_code == 502
    assert (
        response.json()["detail"] == "bw serve locked the vault again during the login, try again"
    )
    assert not session.active
    messages = [record.getMessage() for record in caplog.records]
    assert "Login: unlock check failed, bw serve does not report the vault unlocked" in messages
    assert env.client.get("/api/session").json()["state"] == "locked"


def unlisted_archived(*plain: str) -> tuple[FakeBwServe, dict]:
    """A vault of an account without premium whose tool note is archived: bw lists it in no
    listing but answers it by id."""
    template = {"name": "Computer", "type": 2, "coordinates": []}
    note = tool_note(*plain)
    note["notes"] = json.dumps({"version": 1, "templates": [template]})
    note["archivedDate"] = "2026-10-26T15:00:00.000Z"
    bw = FakeBwServe([copy.deepcopy(LOGIN)])
    bw.archived = [note]
    bw.premium = False
    return bw, template


def export_of(
    monkeypatch: pytest.MonkeyPatch, *items: dict, error: BackupError | None = None
) -> list[str]:
    """The personal export the login reads, the session keys it was asked with."""
    keys: list[str] = []

    async def export(bw_bin: str, session_key: str) -> list[dict]:
        keys.append(session_key)
        if error is not None:
            raise error
        return [copy.deepcopy(i) for i in items]

    monkeypatch.setattr(session_module, "personal_export_items", export)
    return keys


def test_a_login_without_premium_finds_the_archived_note_by_its_remembered_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    bw, template = unlisted_archived()
    keys = export_of(monkeypatch)
    with AppEnv(tmp_path, bw=bw, fake_backups=False) as env:
        env.db.set_setting(TOOL_NOTE_ID, "tool")
        response = env.login()
        assert response.status_code == 200
        assert response.json() == UNLOCKED
        templates = env.client.get("/api/templates").json()
        assert templates["toolNoteId"] == "tool"
        assert templates["templates"] == [template]
        assert keys == []
        assert bw.calls("POST", "/object/item") == 0
        assert bw.put == []
        assert [item["id"] for item in env.session.cache.archived] == ["tool"]


def test_a_login_without_premium_finds_the_archived_note_through_the_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """bwtidy knows no id yet, so the personal export names the note. A changed master
    password then re-encrypts the backups with the plain password the note holds. Its write
    takes the note out of the archive, as bw does without premium, and the cache holds it
    among the active items then."""
    bw, template = unlisted_archived(OLD)
    keys = export_of(monkeypatch, LOGIN, bw.archived[0])
    backups = tmp_path / "backups"
    write_backups(backups, OLD)
    with AppEnv(tmp_path, bw=bw, fake_backups=False, backup_dir=backups) as env:
        response = env.login()
        assert response.status_code == 200
        assert response.json() == {**UNLOCKED, "backupReencryption": {"done": 2, "failed": []}}
        assert keys == [bw.session_key]
        for name in NAMES:
            assert opens_with(env, name, PASSWORD)
        assert bw.calls("POST", "/object/item") == 0
        assert [item_id for item_id, _ in bw.put] == ["tool"]
        assert bw.archived == []
        [note] = [i for i in bw.items if i["id"] == "tool"]
        assert "archivedDate" not in note
        assert plain_fields(note) == []
        templates = env.client.get("/api/templates").json()
        assert templates["toolNoteId"] == "tool"
        assert templates["templates"] == [template]
        assert templates["toolNoteLeavesArchive"] is False
        assert env.db.get_setting(TOOL_NOTE_ID) == "tool"
        assert env.session.cache.archived == []
        [cached] = [i for i in env.session.cache.items if i["id"] == "tool"]
        assert plain_fields(cached) == []


def test_a_login_without_premium_stops_when_bw_serve_fails_to_answer_the_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Only bw serve's Not found means the remembered note is gone. A 500 stops the login
    before it exports or writes anything."""
    bw, _ = unlisted_archived()
    bw.fail_at.add(("GET", "/object/item/tool"))
    bw.fail_status = 500
    keys = export_of(monkeypatch, LOGIN, bw.archived[0])
    with AppEnv(tmp_path, bw=bw, fake_backups=False) as env:
        env.db.set_setting(TOOL_NOTE_ID, "tool")
        response = env.login()
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert "failed to answer an item that may be the note (forced failure)" in detail
        assert "created no new note" in detail
        assert keys == []
        assert bw.calls("POST", "/object/item") == 0
        assert bw.put == []
        assert env.state() == "locked"
        assert env.db.get_setting(TOOL_NOTE_ID) == "tool"


def test_a_login_without_premium_stops_when_the_export_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    bw, _ = unlisted_archived()
    export_of(monkeypatch, error=BackupError("personal export", "bw exited with 1: refused"))
    with AppEnv(tmp_path, bw=bw, fake_backups=False) as env:
        response = env.login()
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert "personal export failed (bw exited with 1: refused)" in detail
        assert "created no new note" in detail
        assert bw.calls("POST", "/object/item") == 0
        assert bw.put == []
        assert env.state() == "locked"
        assert not bw.unlocked


def test_a_login_reads_the_server_version_once_from_the_server_bw_is_logged_in_to(env: AppEnv):
    env.login()
    assert env.server_urls == ["https://vaultwarden"]
    assert env.session.server == ServerVersion(vaultwarden=True, release=TESTED)
    env.client.get("/api/session")
    env.client.get("/api/dummy")
    assert env.server_urls == ["https://vaultwarden"]
    env.client.delete("/api/session")
    assert env.session.server is None
    env.login()
    assert env.server_urls == ["https://vaultwarden", "https://vaultwarden"]


@pytest.mark.parametrize(
    "server",
    [
        ServerVersion(vaultwarden=True, release=TESTED),
        ServerVersion(vaultwarden=True, release=(1, 38, 0)),
        NOT_VAULTWARDEN,
        None,
    ],
)
def test_no_server_warning_at_the_tested_version_or_later_or_on_another_server(
    env: AppEnv, server: ServerVersion | None
):
    env.server_version = server
    assert "serverWarning" not in env.login().json()
    assert "serverWarning" not in env.client.get("/api/session").json()


def test_the_session_warns_about_a_vaultwarden_older_than_the_tested_one(env: AppEnv):
    env.server_version = ServerVersion(vaultwarden=True, release=(1, 37, 4))
    expected = (
        "Your Vaultwarden server runs 1.37.4, older than 1.38.0, the version bwtidy is tested"
        " with. Changes may fail. Update the server to be safe."
    )
    assert env.login().json()["serverWarning"] == expected
    assert env.client.get("/api/session").json()["serverWarning"] == expected
    env.client.delete("/api/session")
    assert "serverWarning" not in env.client.get("/api/session").json()


def test_the_session_warns_about_a_vaultwarden_whose_version_cannot_be_read(env: AppEnv):
    env.server_version = ServerVersion(vaultwarden=True)
    text = env.login().json()["serverWarning"]
    assert text.startswith("bwtidy could not read the version of your Vaultwarden server.")


def test_a_failing_server_check_never_fails_the_login(
    env: AppEnv, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    async def fail(url: str | None) -> ServerVersion | None:
        raise RuntimeError("https://secret.example")

    monkeypatch.setattr(env.session, "_read_server", fail)
    with caplog.at_level(logging.WARNING, logger="bwtidy"):
        response = env.login()
    assert response.status_code == 200
    assert "serverWarning" not in response.json()
    assert env.session.server is None
    assert "Login: the server check failed (RuntimeError)" in caplog.text
    assert_absent("secret.example", caplog.text, "the log")
