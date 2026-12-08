"""GET /api/backups/{name} downloads a backup, DELETE /api/backups/{name} deletes one
(docs/reference/ui.md, Change log)."""

import asyncio
import io
import json
import threading
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import bwtidy.backups.keeper as keeper_module
from bwtidy import passphrase
from bwtidy.backups.crypto import decrypt_backup
from bwtidy.backups.files import BackupError
from bwtidy.backups.reader import BackupContents
from bwtidy.protocol import REQUEST_HEADER, SESSION_COOKIE, backup_name
from bwtidy.writes.path import WritePath
from tests.support.app_env import AppEnv
from tests.support.fake_bw import PASSWORD
from tests.support.quiet import assert_absent

NOW = datetime(2026, 10, 29, 12, 0, 0, tzinfo=UTC)
## what an age file starts with, so a download is checked without decrypting it
AGE_HEADER = b"age-encryption.org/v1\n"


@pytest.fixture
def started(tmp_path: Path) -> Iterator[AppEnv]:
    with AppEnv(tmp_path, fake_backups=False) as env:
        yield env


@pytest.fixture
def app(started: AppEnv) -> FastAPI:
    return started.app


@pytest.fixture
def writes(started: AppEnv) -> WritePath:
    return started.writes


@pytest.fixture
def client(started: AppEnv) -> TestClient:
    return started.client


@pytest.fixture
def logged_in(client: TestClient) -> TestClient:
    assert client.post("/api/session", json={"password": PASSWORD}).status_code == 200
    return client


def write_backup(tmp_path: Path, age_in_hours: float, content: bytes = AGE_HEADER + b"x") -> str:
    """A file that looks like a backup in the backups directory, with a stored fingerprint."""
    directory = tmp_path / "backups"
    directory.mkdir(exist_ok=True)
    name = backup_name(NOW - timedelta(hours=age_in_hours))
    (directory / name).write_bytes(content)
    return name


@pytest.fixture
def backups(tmp_path: Path, logged_in: TestClient, writes: WritePath) -> list[str]:
    """Three backups, newest first, each with a fingerprint in SQLite."""
    names = [write_backup(tmp_path, age) for age in (1, 2, 3)]
    for name in names:
        writes.db.set_backup_fingerprint(name, f"print-of-{name}")
    return names


def test_the_routes_need_a_session(client: TestClient, tmp_path: Path):
    name = write_backup(tmp_path, 1)
    assert client.get(f"/api/backups/{name}").status_code == 401
    assert client.delete(f"/api/backups/{name}").status_code == 401


def test_a_known_backup_downloads_as_a_file(logged_in: TestClient, backups: list[str]):
    name = backups[1]
    response = logged_in.get(f"/api/backups/{name}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"] == f'attachment; filename="{name}"'
    assert response.content == AGE_HEADER + b"x"


def test_an_unknown_name_or_a_path_is_404(
    logged_in: TestClient, backups: list[str], tmp_path: Path
):
    (tmp_path / "secret.txt").write_text("not a backup")
    assert logged_in.get("/api/backups/20260101T000000Z.zip.age").status_code == 404
    assert logged_in.get("/api/backups/secret.txt").status_code == 404
    assert logged_in.get("/api/backups/..%2Fsecret.txt").status_code == 404
    assert logged_in.get("/api/backups/../secret.txt").status_code in (404, 405)
    assert logged_in.delete("/api/backups/20260101T000000Z.zip.age").status_code == 404
    assert logged_in.delete("/api/backups/..%2Fsecret.txt").status_code == 404
    assert (tmp_path / "secret.txt").exists()


def test_deleting_an_old_backup_removes_the_file_and_its_fingerprint(
    logged_in: TestClient, backups: list[str], tmp_path: Path, writes: WritePath
):
    old = backups[2]
    response = logged_in.delete(f"/api/backups/{old}")
    assert response.status_code == 204
    assert not (tmp_path / "backups" / old).exists()
    assert writes.db.backup_fingerprint(old) is None
    assert writes.db.backup_fingerprint(backups[0]) is not None
    listed = [b["name"] for b in logged_in.get("/api/backups").json()]
    assert listed == backups[:2]


def test_the_newest_backup_cannot_be_deleted(
    logged_in: TestClient, backups: list[str], tmp_path: Path, writes: WritePath
):
    newest = backups[0]
    response = logged_in.delete(f"/api/backups/{newest}")
    assert response.status_code == 409
    assert "newest" in response.json()["detail"]
    assert (tmp_path / "backups" / newest).exists()
    assert writes.db.backup_fingerprint(newest) is not None


def test_the_backup_a_running_write_selected_cannot_be_deleted(
    started: AppEnv, logged_in: TestClient, backups: list[str], tmp_path: Path
):
    selected = backups[1]
    ## what backup_for_write leaves while its write runs
    started.keeper._write_backup = selected
    response = logged_in.delete(f"/api/backups/{selected}")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Backup {selected} is what the write under way was taken with."
    )
    assert (tmp_path / "backups" / selected).exists()

    started.keeper.release_write_backup()
    assert logged_in.delete(f"/api/backups/{selected}").status_code == 204


def test_a_backup_a_failed_entry_was_taken_with_cannot_be_deleted(
    logged_in: TestClient, backups: list[str], tmp_path: Path, writes: WritePath
):
    old = backups[2]
    entry_id = writes.db.add_queue_entry(
        "mcp",
        "Set login.username of 1 item",
        json.dumps(
            {"kind": "setLeaf", "itemId": "login-1", "column": "login.username", "value": "x"}
        ),
        status="failed",
        result=json.dumps({"error": "writeFailed", "detail": "boom", "backup": old}),
    )
    response = logged_in.delete(f"/api/backups/{old}")
    assert response.status_code == 409
    assert f"#{entry_id}" in response.json()["detail"]
    assert (tmp_path / "backups" / old).exists()

    assert logged_in.post("/api/queue/dismiss", json={"ids": [entry_id]}).status_code == 200
    assert logged_in.delete(f"/api/backups/{old}").status_code == 204


def test_a_backup_a_queued_restore_reads_cannot_be_deleted(
    logged_in: TestClient, backups: list[str], tmp_path: Path, writes: WritePath
):
    old = backups[1]
    entry_id = writes.db.add_queue_entry(
        "ui",
        f"Restore 1 item from {old}",
        json.dumps(
            {"kind": "restoreItems", "backup": old, "itemIds": ["login-1"], "revisionDates": {}}
        ),
    )
    response = logged_in.delete(f"/api/backups/{old}")
    assert response.status_code == 409
    assert f"#{entry_id}" in response.json()["detail"]
    assert (tmp_path / "backups" / old).exists()


def test_the_decrypted_copy_in_ram_goes_with_the_file(
    logged_in: TestClient, backups: list[str], writes: WritePath
):
    old = backups[2]
    reader = writes.backups
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("raw/items.json", "[]")
        archive.writestr("raw/trash.json", "[]")
        archive.writestr("raw/archived.json", "[]")
    reader._last = BackupContents(old, buffer.getvalue())
    assert logged_in.delete(f"/api/backups/{old}").status_code == 204
    assert reader._last is None


def test_a_failed_backup_by_hand_answers_500_with_its_text(
    app: FastAPI, logged_in: TestClient, monkeypatch: pytest.MonkeyPatch
):
    async def fails() -> None:
        raise BackupError("export", "exit 1")

    monkeypatch.setattr(app.state.bw.backups, "take_backup", fails)
    response = logged_in.post("/api/backups")
    assert (response.status_code, response.json()) == (
        500,
        {"detail": "Backup failed at export: exit 1"},
    )


OLD = "the password before the change"
BETWEEN = "the password between the changes"
HEADERS = {REQUEST_HEADER: "1"}
## oldest first: the first and the newest in OLD, the middle one in BETWEEN
EARLIER = [(30, OLD), (20, BETWEEN), (10, OLD)]


@pytest.fixture
def earlier(tmp_path: Path, client: TestClient) -> list[str]:
    """Backups the login finds that do not open with the master password, newest first."""
    names = []
    for age, password in EARLIER:
        name = backup_name(NOW - timedelta(hours=age))
        (tmp_path / "backups").mkdir(exist_ok=True)
        (tmp_path / "backups" / name).write_bytes(passphrase.encrypt(name.encode(), password))
        names.append(name)
    assert client.post("/api/session", json={"password": PASSWORD}).status_code == 200
    return list(reversed(names))


def opens_with(tmp_path: Path, name: str, password: str) -> bool:
    try:
        return decrypt_backup(tmp_path / "backups" / name, password) == name.encode()
    except BackupError:
        return False


def give(client: TestClient, password: str, headers: dict[str, str] = HEADERS):
    return client.post(
        "/api/backups/earlier-password", json={"password": password}, headers=headers
    )


def old_names(client: TestClient) -> list[str]:
    return [b["name"] for b in client.get("/api/backups").json() if b["old"]]


def test_the_listing_marks_the_old_backups(client: TestClient, earlier: list[str]):
    listed = client.get("/api/backups").json()
    assert [(b["name"], b["old"]) for b in listed] == [(name, True) for name in earlier]


def test_an_earlier_password_tries_the_most_recent_old_backup_first(
    tmp_path: Path,
    client: TestClient,
    earlier: list[str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    tried: list[str] = []
    reencrypt = keeper_module.reencrypt_one

    def recording(directory: Path, name: str, old: str, new: str) -> bool:
        tried.append(name)
        return reencrypt(directory, name, old, new)

    monkeypatch.setattr(keeper_module, "reencrypt_one", recording)
    caplog.set_level("DEBUG")
    response = give(client, OLD)
    assert response.status_code == 200
    assert response.json() == {"reencrypted": 2, "left": 1}
    assert tried == earlier
    assert opens_with(tmp_path, earlier[0], PASSWORD)
    assert opens_with(tmp_path, earlier[2], PASSWORD)
    ## the one it does not open stays old, it needs another earlier password
    assert opens_with(tmp_path, earlier[1], BETWEEN)
    assert old_names(client) == [earlier[1]]

    tried.clear()
    assert give(client, BETWEEN).json() == {"reencrypted": 1, "left": 0}
    assert tried == [earlier[1]]
    assert all(opens_with(tmp_path, name, PASSWORD) for name in earlier)
    assert old_names(client) == []
    for password in (OLD, BETWEEN, PASSWORD):
        assert_absent(password, caplog.text, "the log")


def test_a_password_that_does_not_open_a_generation_skips_the_rest_of_it(
    tmp_path: Path, started: AppEnv, earlier: list[str], monkeypatch: pytest.MonkeyPatch
):
    """The backups recorded under one earlier generation share its master password: one pass
    tells the whole generation. Files recorded as earlier are each tried on their own."""
    generations = started.keeper.generations
    in_old = [backup_name(NOW - timedelta(hours=age)) for age in (8, 6, 4)]
    for name in in_old:
        (tmp_path / "backups" / name).write_bytes(passphrase.encrypt(name.encode(), OLD))
    generations.record(in_old, "1" * 16)
    tried: list[str] = []
    reencrypt = keeper_module.reencrypt_one

    def recording(directory: Path, name: str, old: str, new: str) -> bool:
        tried.append(name)
        return reencrypt(directory, name, old, new)

    monkeypatch.setattr(keeper_module, "reencrypt_one", recording)
    assert give(started.client, BETWEEN).json() == {"reencrypted": 1, "left": 5}
    newest_first = list(reversed(in_old))
    assert tried == [newest_first[0], *earlier]
    assert opens_with(tmp_path, earlier[1], PASSWORD)

    tried.clear()
    assert give(started.client, OLD).json() == {"reencrypted": 5, "left": 0}
    assert tried == [*newest_first, earlier[0], earlier[2]]
    assert all(opens_with(tmp_path, name, PASSWORD) for name in [*in_old, *earlier])


def test_a_password_that_opens_nothing_counts_like_a_wrong_login_password(
    tmp_path: Path, started: AppEnv, earlier: list[str]
):
    for _ in range(3):
        response = give(started.client, "wrong")
        assert response.status_code == 422
        assert response.json() == {
            "detail": "This password opens none of the old backups. They may need an even "
            "earlier master password."
        }
    refused = give(started.client, OLD)
    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "1"
    assert all(
        opens_with(tmp_path, name, password)
        for name, (_, password) in zip(reversed(earlier), EARLIER, strict=True)
    )
    started.clock.advance(1)
    assert give(started.client, OLD).status_code == 200
    ## the backoff is the login's
    assert started.login("wrong").status_code == 401


def test_the_routes_need_the_request_header_and_a_session(client: TestClient, earlier: list[str]):
    assert give(client, OLD, headers={}).status_code == 403
    assert client.post("/api/backups/earlier-password/skip").status_code == 403
    assert old_names(client) == earlier
    assert client.delete("/api/session").status_code == 204
    assert give(client, OLD).status_code == 401
    assert client.post("/api/backups/earlier-password/skip", headers=HEADERS).status_code == 401


def test_a_run_cut_off_midway_leaves_every_backup_readable_and_can_go_again(
    tmp_path: Path, client: TestClient, earlier: list[str], monkeypatch: pytest.MonkeyPatch
):
    reencrypt = keeper_module.reencrypt_one
    calls = 0

    def cut(directory: Path, name: str, old: str, new: str) -> bool:
        nonlocal calls
        calls += 1
        if calls > 1:
            raise BackupError("write", "No space left on device")
        return reencrypt(directory, name, old, new)

    monkeypatch.setattr(keeper_module, "reencrypt_one", cut)
    assert give(client, OLD).status_code == 500
    assert opens_with(tmp_path, earlier[0], PASSWORD)
    assert opens_with(tmp_path, earlier[2], OLD)
    assert old_names(client) == earlier[1:]
    monkeypatch.setattr(keeper_module, "reencrypt_one", reencrypt)
    assert give(client, OLD).json() == {"reencrypted": 1, "left": 1}
    assert opens_with(tmp_path, earlier[2], PASSWORD)


def test_two_runs_at_once_reencrypt_each_backup_once(
    tmp_path: Path, started: AppEnv, earlier: list[str], monkeypatch: pytest.MonkeyPatch
):
    done: list[str] = []
    reencrypt = keeper_module.reencrypt_one

    def recording(directory: Path, name: str, old: str, new: str) -> bool:
        opened = reencrypt(directory, name, old, new)
        if opened:
            done.append(name)
        return opened

    monkeypatch.setattr(keeper_module, "reencrypt_one", recording)

    async def both() -> tuple:
        keeper = started.keeper
        return await asyncio.gather(keeper.reencrypt_old(OLD), keeper.reencrypt_old(OLD))

    first, second = started.call(both)
    assert sorted(done) == sorted([earlier[0], earlier[2]])
    assert first.reencrypted + second.reencrypted == 2
    assert opens_with(tmp_path, earlier[0], PASSWORD)
    assert opens_with(tmp_path, earlier[2], PASSWORD)


def test_continue_without_it_deletes_nothing(tmp_path: Path, started: AppEnv, earlier: list[str]):
    started.keeper.generations.ask()
    assert started.session_status()["askPreviousPassword"] is True
    response = started.client.post("/api/backups/earlier-password/skip", headers=HEADERS)
    assert response.status_code == 204
    assert "askPreviousPassword" not in started.session_status()
    assert sorted(p.name for p in (tmp_path / "backups").iterdir()) == sorted(earlier)
    assert old_names(started.client) == earlier


def test_retry_after_a_rewrite_before_its_generation_was_recorded(
    tmp_path: Path, logged_in: TestClient, started: AppEnv
):
    newest, older = [write_backup(tmp_path, hours) for hours in (1, 2)]
    directory = tmp_path / "backups"
    for name in (newest, older):
        (directory / name).write_bytes(passphrase.encrypt(name.encode(), OLD))
    started.keeper.generations.record([newest, older], "1" * 16)
    assert keeper_module.reencrypt_one(directory, newest, OLD, PASSWORD)

    assert give(logged_in, OLD).json() == {"reencrypted": 1, "left": 0}
    assert all(opens_with(tmp_path, name, PASSWORD) for name in (newest, older))
    assert old_names(logged_in) == []


def test_a_damaged_backup_does_not_block_others_in_its_generation(
    tmp_path: Path, logged_in: TestClient, started: AppEnv
):
    newest, older = [write_backup(tmp_path, hours) for hours in (1, 2)]
    directory = tmp_path / "backups"
    for name in (newest, older):
        (directory / name).write_bytes(passphrase.encrypt(name.encode(), OLD))
    started.keeper.generations.record([newest, older], "1" * 16)
    (directory / newest).write_bytes(b"damaged")

    assert give(logged_in, OLD).json() == {"reencrypted": 1, "left": 1}
    assert opens_with(tmp_path, older, PASSWORD)
    assert (directory / newest).read_bytes() == b"damaged"
    assert old_names(logged_in) == [newest]


def test_logout_finishes_only_the_file_in_progress_and_refuses_the_waiting_tab(
    tmp_path: Path, started: AppEnv, earlier: list[str], monkeypatch: pytest.MonkeyPatch
):
    token = started.client.cookies[SESSION_COOKIE]
    reencrypt = keeper_module.reencrypt_one

    async def concurrent_requests() -> tuple[int, int, int]:
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        release = threading.Event()

        def blocked(directory: Path, name: str, old: str, new: str) -> bool:
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(timeout=3)
            return reencrypt(directory, name, old, new)

        monkeypatch.setattr(keeper_module, "reencrypt_one", blocked)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=started.app),
            base_url=started.base_url,
            headers={**HEADERS, "Cookie": f"{SESSION_COOKIE}={token}"},
        ) as client:
            path = "/api/backups/earlier-password"
            first = asyncio.create_task(client.post(path, json={"password": OLD}))
            await asyncio.wait_for(entered.wait(), timeout=3)
            second = asyncio.create_task(client.post(path, json={"password": BETWEEN}))
            logout = asyncio.create_task(client.delete("/api/session"))
            await asyncio.sleep(0)
            assert started.session.busy
            assert not logout.done()
            release.set()
            one, two, ended = await asyncio.gather(first, second, logout)
            return one.status_code, two.status_code, ended.status_code

    assert started.call(concurrent_requests) == (401, 401, 204)
    assert opens_with(tmp_path, earlier[0], PASSWORD)
    assert opens_with(tmp_path, earlier[1], BETWEEN)
    assert opens_with(tmp_path, earlier[2], OLD)
    assert started.login().status_code == 200
    assert give(started.client, OLD).json() == {"reencrypted": 1, "left": 1}
    assert give(started.client, BETWEEN).json() == {"reencrypted": 1, "left": 0}
