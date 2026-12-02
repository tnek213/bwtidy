"""Unlock and the login session against a real bw serve in the dev stack (app fixture)."""

import secrets
from pathlib import Path

import pytest
from fastapi import FastAPI
from support.app import App, Elsewhere, tool_notes
from support.cli import EMAIL, PASSWORD, SERVER, BwCli, set_premium

from bwtidy.vault.tool_note import (
    BACKUP_PASSWORD_FIELD,
    HIDDEN_FIELD,
    TOOL_NOTE_NAME,
    backup_password,
    find_tool_note,
)
from tests.support.section_changes import add_template, changes

pytestmark = pytest.mark.integration


def test_login_unlocks_and_creates_the_tool_note(app: App, bw_cli: BwCli):
    response = app.login()
    assert response.status_code == 200
    logged_in = {"loggedIn": True, "server": SERVER, "email": EMAIL}
    unlocked = {"state": "unlocked", "mcpEnabled": False, "mcpToken": False, "bwLogin": logged_in}
    assert response.json() == unlocked
    assert app.client.get("/api/session").json() == unlocked
    assert app.session.cache.loaded
    key = app.session.session_key
    assert key
    ## the key from bw serve's unlock must work for the CLI, backups run bw export with it
    [note] = tool_notes(bw_cli, key)
    [field] = note["fields"]
    assert field["name"] == BACKUP_PASSWORD_FIELD
    assert field["type"] == HIDDEN_FIELD
    ## compared without assert ==, so a mismatch never prints the value
    same = secrets.compare_digest(field["value"].encode(), PASSWORD.encode())
    assert same, "backup-password is not the master password"


def test_second_login_keeps_one_tool_note(app: App, bw_cli: BwCli):
    assert app.login().status_code == 200
    first = app.session.session_key
    assert app.login().status_code == 200
    key = app.session.session_key
    assert key
    assert key != first
    assert len(tool_notes(bw_cli, key)) == 1


def test_logout_locks_the_vault(app: App, bw_cli: BwCli):
    assert app.login().status_code == 200
    key = app.session.session_key
    assert key
    assert bw_cli.status(session=key) == "unlocked"
    assert app.client.delete("/api/session").status_code == 204
    assert app.state() == "locked"
    assert app.session.session_key is None
    ## bw serve's lock also invalidates the session key for the CLI
    assert bw_cli.status(session=key) == "locked"
    assert bw_cli.status() == "locked"


def test_wrong_password_gives_401(app: App, bw_cli: BwCli):
    response = app.login("not-the-master-password")
    assert response.status_code == 401
    assert response.json() == {"detail": "Wrong master password"}
    assert app.state() == "locked"
    assert bw_cli.status() == "locked"


def test_a_wrong_password_while_a_session_runs_keeps_it(app: App, bw_cli: BwCli):
    """The check against the running session's password hash runs the real scrypt."""
    assert app.login().status_code == 200
    key = app.session.session_key
    assert key
    response = app.login("not-the-master-password")
    assert response.status_code == 401
    assert response.json() == {"detail": "Wrong master password"}
    assert app.state() == "unlocked"
    ## compared into a bool first, so a mismatch never prints the key
    kept = app.session.session_key == key
    assert kept
    assert bw_cli.status(session=key) == "unlocked"
    assert app.login().status_code == 200
    replaced = app.session.session_key != key
    assert replaced
    assert app.client.delete("/api/session").status_code == 204


def test_second_login_reuses_the_archived_tool_note(app: App, bw_cli: BwCli, tmp_path: Path):
    assert app.login().status_code == 200
    app.settle()
    client = app.client
    stored = client.get("/api/templates").json()
    note_id = stored["toolNoteId"]
    assert note_id
    template = {
        "name": "Archive regression",
        "type": 2,
        "coordinates": [{"kind": "field", "name": "Shelf label", "fieldType": 0}],
    }
    body = {**changes(add_template(template)), "revisionDate": stored["revisionDate"]}
    assert client.put("/api/templates", json=body).status_code == 202
    committed = client.post("/api/queue/commit")
    assert committed.status_code == 200
    assert committed.json()["failed"] == []
    assert client.get("/api/templates").json()["templates"] == [template]
    app.settle()

    Elsewhere(app, bw_cli, tmp_path).archive(note_id)
    try:
        assert app.login().status_code == 200
        app.settle()
        key = app.session.session_key
        assert key
        active_ids = [note["id"] for note in tool_notes(bw_cli, key)]
        archived = bw_cli.json("list", "items", "--archived", session=key)
        archived_ids = [
            note["id"]
            for note in archived
            if note["type"] == 2
            and note["name"] == TOOL_NOTE_NAME
            and note.get("organizationId") is None
        ]
        assert active_ids == []
        assert archived_ids == [note_id]

        saved = client.get("/api/templates").json()
        assert saved["toolNoteId"] == note_id
        assert saved["templates"] == [template]
        found = find_tool_note(app.session.cache, app.session.tool_note_id)
        assert found is not None
        assert found["id"] == note_id
        password = backup_password(found)
        same = password is not None and secrets.compare_digest(password.encode(), PASSWORD.encode())
        assert same, "backup-password is not the master password"

        second = {
            "name": "Archive follow-up",
            "type": 2,
            "coordinates": [{"kind": "field", "name": "Shelf location", "fieldType": 0}],
        }
        body = {**changes(add_template(second)), "revisionDate": saved["revisionDate"]}
        assert client.put("/api/templates", json=body).status_code == 202
        committed = client.post("/api/queue/commit")
        assert committed.status_code == 200
        assert committed.json()["failed"] == []
        updated = client.get("/api/templates").json()
        assert updated["toolNoteId"] == note_id
        assert updated["templates"] == [template, second]
        assert updated["revisionDate"] != saved["revisionDate"]

        bw_cli.run("sync", session=key)
        archived = bw_cli.json("list", "items", "--archived", session=key)
        revisions = [
            note["revisionDate"]
            for note in archived
            if note["id"] == note_id and note.get("archivedDate")
        ]
        assert revisions == [updated["revisionDate"]]
        assert len(tool_notes(bw_cli, key)) == 0
    finally:
        key = app.session.session_key
        assert key
        bw_cli.run("restore", "item", note_id, session=key)


def restart_bw_serve(app: App, premium: bool) -> None:
    """End the session, give the CLI state these premium flags and restart bw serve.

    bw serve reads the flags from its state once and keeps them, so only a new bw serve
    takes them."""
    assert app.client.delete("/api/session").status_code == 204
    set_premium(premium)
    fastapi_app = app.client.app
    assert isinstance(fastapi_app, FastAPI)
    process = fastapi_app.state.bw.bw_serve
    assert process is not None
    assert app.client.portal is not None
    app.client.portal.call(process.stop)
    app.client.portal.call(process.start)


def test_a_login_without_premium_finds_the_unlisted_archived_tool_note(
    app: App, bw_cli: BwCli, tmp_path: Path
):
    """Without premium bw lists no archived item, but bw serve answers the note by id and the
    personal export holds it. A backup without premium fails on the seeded vault's personal
    attachments, so premium comes back before the save, which needs a backup."""
    assert app.login().status_code == 200
    app.settle()
    client = app.client
    stored = client.get("/api/templates").json()
    note_id = stored["toolNoteId"]
    assert note_id
    ## an earlier test of the module may have left templates in the note
    earlier = stored["templates"]
    template = {
        "name": "Unlisted archive",
        "type": 2,
        "coordinates": [{"kind": "field", "name": "Shelf label", "fieldType": 0}],
    }
    body = {**changes(add_template(template)), "revisionDate": stored["revisionDate"]}
    assert client.put("/api/templates", json=body).status_code == 202
    committed = client.post("/api/queue/commit")
    assert committed.status_code == 200
    assert committed.json()["failed"] == []
    app.settle()

    Elsewhere(app, bw_cli, tmp_path).archive(note_id)
    key = app.session.session_key
    assert key
    bw_cli.run("sync", session=key)
    assert client.portal is not None
    portal, bw_serve = client.portal, app.session.client
    restart_bw_serve(app, premium=False)
    try:
        assert app.login().status_code == 200
        ## before the login's backup settles: its bw commands fetch the premium flags again
        assert portal.call(bw_serve.archive_listed) is False, "bw lists the archive"
        saved = client.get("/api/templates").json()
        assert saved["toolNoteId"] == note_id
        assert saved["templates"] == [*earlier, template]
        found = find_tool_note(app.session.cache, app.session.tool_note_id)
        assert found is not None
        assert found["id"] == note_id
        assert found["archivedDate"]
        password = backup_password(found)
        same = password is not None and secrets.compare_digest(password.encode(), PASSWORD.encode())
        assert same, "backup-password is not the master password"
        app.settle()
        key = app.session.session_key
        assert key
        assert tool_notes(bw_cli, key) == [], "the login created a second note"

        restart_bw_serve(app, premium=True)
        assert app.login().status_code == 200
        app.settle()
        saved = client.get("/api/templates").json()
        assert saved["toolNoteId"] == note_id
        second = {
            "name": "Unlisted follow-up",
            "type": 2,
            "coordinates": [{"kind": "field", "name": "Shelf location", "fieldType": 0}],
        }
        body = {**changes(add_template(second)), "revisionDate": saved["revisionDate"]}
        assert client.put("/api/templates", json=body).status_code == 202
        committed = client.post("/api/queue/commit")
        assert committed.status_code == 200
        assert committed.json()["failed"] == []
        updated = client.get("/api/templates").json()
        assert updated["toolNoteId"] == note_id
        assert updated["templates"] == [*earlier, template, second]

        key = app.session.session_key
        assert key
        bw_cli.run("sync", session=key)
        note = bw_cli.json("get", "item", note_id, session=key)
        assert note["archivedDate"], "the save took the note out of the archive"
        assert note["revisionDate"] == updated["revisionDate"]
        assert tool_notes(bw_cli, key) == []
    finally:
        restart_bw_serve(app, premium=True)
        assert app.login().status_code == 200
        key = app.session.session_key
        assert key
        bw_cli.run("sync", "--force", session=key)
        bw_cli.run("restore", "item", note_id, session=key)
