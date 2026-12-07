"""The in-process app against the dev stack, the items made elsewhere and the tool note helpers."""

import base64
import json
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from bwtidy.backups.keeper import BackupKeeper
from bwtidy.protocol import LOGIN_HEADER, REQUEST_HEADER
from bwtidy.session import SessionManager
from bwtidy.vault.cache import list_items_settled, list_until
from bwtidy.vault.tool_note import TOOL_NOTE_NAME
from bwtidy.writes.path import WritePath
from support.cli import EMAIL, PASSWORD, SERVER, BwCli, set_premium
from tests.support.master_password import change_master_password

## how long a bw login through the console routes may take
CLI_LOGIN_TIMEOUT = 120.0


class App:
    """The app running in-process against the dev stack, with its login session."""

    def __init__(
        self,
        client: TestClient,
        session: SessionManager,
        writes: WritePath,
        backups: BackupKeeper,
        data_dir: Path,
    ) -> None:
        self.client = client
        self.session = session
        self.writes = writes
        self.backups = backups
        self.data_dir = data_dir

    def login(self, password: str = PASSWORD):
        return self.client.post("/api/session", json={"password": password})

    def settle(self) -> None:
        """Wait for the background backup a login or a write started (seconds, with bw)."""
        assert self.client.portal is not None
        self.client.portal.call(self.backups.wait_for_background_backup)

    def state(self) -> str:
        return self.client.get("/api/session").json()["state"]

    def beat(self) -> None:
        """Beat as the browser does every 30 s: a test that runs longer than the heartbeat
        timeout (120 s, a slow run on a loaded host) without a beat sees the session end."""
        assert self.client.post("/api/session/heartbeat").status_code == 204


def cli_login(app: App, password: str) -> Any:
    """Log the CLI in through the console routes and finish with the unlock, as the web UI
    does. The finish's answer."""
    started = app.client.post(
        "/api/bw-login", json={"server": SERVER, "email": EMAIL, "password": password}
    )
    assert started.status_code == 200, started.text
    headers = {LOGIN_HEADER: started.json()["loginId"]}
    after = 0
    deadline = time.monotonic() + CLI_LOGIN_TIMEOUT
    while True:
        response = app.client.get(f"/api/bw-login/output?after={after}", headers=headers)
        assert response.status_code == 200, response.text
        out = response.json()
        after = out["next"]
        if not out["running"]:
            break
        assert time.monotonic() < deadline, "bw login hangs"
        time.sleep(0.5)
    assert out["exitCode"] == 0, "bw login failed"
    return app.client.post("/api/bw-login/finish", headers=headers)


def change_password(app: App, old: str, new: str) -> Any:
    """Change the dev account's master password from old to new and log in with new, as a user
    does: log the CLI out through the app (its login holds the old keys), change the password
    in Vaultwarden, log the CLI in again. The answer of the login's unlock."""
    assert app.login(old).status_code == 200
    app.settle()
    assert app.client.post("/api/bw-logout", headers={REQUEST_HEADER: "1"}).status_code == 204
    change_master_password(EMAIL, old, new)
    return cli_login(app, new)


def tool_notes(bw_cli: BwCli, session: str) -> list[dict[str, Any]]:
    bw_cli.run("sync", session=session)
    items = bw_cli.json("list", "items", "--search", TOOL_NOTE_NAME, session=session)
    return [
        i
        for i in items
        if i["type"] == 2 and i["name"] == TOOL_NOTE_NAME and i.get("organizationId") is None
    ]


def purge_tool_notes(bw_cli: BwCli) -> None:
    key = bw_cli.unlock()
    try:
        for note in tool_notes(bw_cli, key):
            bw_cli.run("delete", "item", note["id"], "--permanent", session=key)
    finally:
        bw_cli.run("lock")


class Elsewhere:
    """bw as another device with the app's own session key: items made for one test."""

    def __init__(self, app: App, bw_cli: BwCli, tmp_path: Path) -> None:
        self.app = app
        self.bw_cli = bw_cli
        self.tmp_path = tmp_path
        self.made: list[str] = []
        self.folders: list[str] = []
        ## (organizationId, collection id) of each collection made
        self.collections: list[tuple[str, str]] = []
        assert self.key

    ## read each time, since a new login (without_premium) hands out a new key
    @property
    def key(self) -> str | None:
        return self.app.session.session_key

    def beat(self) -> None:
        self.app.beat()

    def create(self, kind: str, body: dict[str, Any], *options: str) -> dict[str, Any]:
        encoded = base64.b64encode(json.dumps(body).encode()).decode()
        return self.bw_cli.json("create", kind, encoded, *options, session=self.key)

    def item(self, **item: Any) -> str:
        """An item as given, its id."""
        item_id = self.create("item", item)["id"]
        self.made.append(item_id)
        return item_id

    def folder(self, name: str) -> str:
        folder_id = self.create("folder", {"name": name})["id"]
        self.folders.append(folder_id)
        return folder_id

    def collection(self, organization_id: str, name: str) -> str:
        body = {"organizationId": organization_id, "name": name, "groups": [], "users": []}
        made = self.create("org-collection", body, "--organizationid", organization_id)
        self.collections.append((organization_id, made["id"]))
        return made["id"]

    def note_with_attachment(
        self,
        name: str,
        file_name: str,
        content: bytes,
        notes: str = "made by a test",
        **place: Any,
    ) -> str:
        """A secure note with one attachment, place (organizationId, collectionIds) as given."""
        item_id = self.item(type=2, name=name, notes=notes, secureNote={"type": 0}, **place)
        path = self.tmp_path / item_id / file_name
        path.parent.mkdir(parents=True)
        path.write_bytes(content)
        self.bw_cli.run(
            "create", "attachment", "--file", str(path), "--itemid", item_id, session=self.key
        )
        return item_id

    def trash(self, item_id: str) -> None:
        self.bw_cli.run("delete", "item", item_id, session=self.key)

    def archive(self, item_id: str) -> None:
        """Archive the item: every listing but `bw list items --archived` leaves it out."""
        self.bw_cli.run("archive", "item", item_id, session=self.key)

    def backup(self) -> str:
        """A backup by hand, its file name."""
        self.beat()
        response = self.app.client.post("/api/backups")
        assert response.status_code == 201, response.text
        return response.json()["name"]

    def clean_up(self) -> None:
        """Delete the made items, folders and collections for good and let the app see the
        vault as it was.

        A session that ended during the test is started again first, so a failed test still
        deletes its items (test_seed.py counts them) and the next test has a session."""
        if self.app.client.post("/api/session/heartbeat").status_code != 204:
            assert self.app.login().status_code == 200
            self.app.settle()
        for item_id in self.made:
            self.bw_cli.run("delete", "item", item_id, "--permanent", session=self.key)
        self.made.clear()
        for org_id, collection_id in self.collections:
            self.bw_cli.run(
                "delete",
                "org-collection",
                collection_id,
                "--organizationid",
                org_id,
                session=self.key,
            )
        self.collections.clear()
        for folder_id in self.folders:
            self.bw_cli.run("delete", "folder", folder_id, session=self.key)
        self.folders.clear()
        assert self.app.client.portal is not None
        self.app.client.portal.call(self.app.session.client.sync)
        self.app.client.portal.call(self.app.session.cache.load)


def archive_listed(app: App) -> bool:
    """Whether bw serve still takes archived=true, which it drops for an account without
    premium and then lists the items that are not archived.

    Right after a sync that fetched something bw serve answers an empty list for a moment,
    so the answer is asked again until it holds an item."""
    assert app.client.portal is not None
    client = app.session.client
    answer = app.client.portal.call(list_until, client.archived_answer, bool)
    return all(i.get("archivedDate") for i in answer)


def restart_bw_serve(app: App, premium: bool) -> None:
    """End the session, give the CLI state these premium flags, restart bw serve and log in.

    bw serve reads the flags from its state once and keeps them, so only a new bw serve
    takes them. A sync that fetches a change fetches the profile too and sets the flags back,
    so the vault is synced first: the login's sync then finds nothing new. The login's
    background backup is waited for."""
    app.settle()
    assert app.client.portal is not None
    portal = app.client.portal
    portal.call(app.session.client.sync)
    portal.call(list_items_settled, app.session.client)
    assert app.client.delete("/api/session").status_code == 204
    fastapi_app = app.client.app
    assert isinstance(fastapi_app, FastAPI)
    process = fastapi_app.state.bw.bw_serve
    assert process is not None
    portal.call(process.stop)
    set_premium(premium)
    portal.call(process.start)
    assert app.login().status_code == 200
    app.settle()


@contextmanager
def without_premium(app: App) -> Generator[None]:
    """The app logged in to an account without premium for the block, premium back after.

    Setting the flags alone is not enough: a running bw serve keeps the ones it has read.
    Each side has a new bw serve and a new login, so a session key taken before is stale."""
    restart_bw_serve(app, premium=False)
    try:
        assert not archive_listed(app), "bw serve still has premium"
        yield
    finally:
        restart_bw_serve(app, premium=True)
        assert archive_listed(app), "bw serve has no premium again"


def wait_until_listed(app: App, item_id: str) -> None:
    """Sync and wait until bw serve lists an item made or changed elsewhere.

    bw serve knows such an item only after a sync, and right after a sync that fetched
    something it answers "Not found" for every object while it decrypts the items again
    (see WritePath._create). A read of the item before it is listed again fails.
    """
    assert app.client.portal is not None
    app.client.portal.call(app.session.client.sync)

    def listed(items: list[dict[str, Any]]) -> bool:
        return any(i.get("id") == item_id for i in items)

    app.client.portal.call(list_until, app.session.client.list_items, listed)
