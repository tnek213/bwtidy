"""Unlock and the login session against a real bw serve in the dev stack (app fixture)."""

import secrets
from pathlib import Path

import pytest
from support.app import App, Elsewhere, tool_notes, without_premium
from support.cli import EMAIL, PASSWORD, SERVER, BwCli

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


def note_in_bw_serve(app: App) -> dict:
    """The tool note as bw serve answers it, through the app's own client."""
    note = find_tool_note(app.session.cache, app.session.tool_note_id)
    assert note is not None
    assert app.client.portal is not None
    return app.client.portal.call(app.session.client.get_item, note["id"])


def test_the_login_keeps_the_master_password_reprompt_on(app: App):
    assert app.login().status_code == 200
    app.settle()
    note = note_in_bw_serve(app)
    assert note["reprompt"] == 1
    ## bw serve does not ask for the master password, it answers the field as before
    password = backup_password(note)
    same = password is not None and secrets.compare_digest(password.encode(), PASSWORD.encode())
    assert same, "bw serve did not answer backup-password"

    assert app.client.portal is not None
    turned_off = app.client.portal.call(
        app.session.client.put_item, note["id"], {**note, "reprompt": 0}
    )
    assert turned_off["reprompt"] == 0
    assert app.login().status_code == 200
    app.settle()
    note = note_in_bw_serve(app)
    assert note["reprompt"] == 1

    assert app.login().status_code == 200
    app.settle()
    again = note_in_bw_serve(app)
    assert again["reprompt"] == 1
    assert again["revisionDate"] == note["revisionDate"]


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
    try:
        with without_premium(app):
            saved = client.get("/api/templates").json()
            assert saved["toolNoteId"] == note_id
            assert saved["templates"] == [*earlier, template]
            found = find_tool_note(app.session.cache, app.session.tool_note_id)
            assert found is not None
            assert found["id"] == note_id
            assert found["archivedDate"]
            password = backup_password(found)
            same = password is not None and secrets.compare_digest(
                password.encode(), PASSWORD.encode()
            )
            assert same, "backup-password is not the master password"
            key = app.session.session_key
            assert key
            assert tool_notes(bw_cli, key) == [], "the login created a second note"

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
        key = app.session.session_key
        assert key
        bw_cli.run("restore", "item", note_id, session=key)


def test_a_save_without_premium_takes_the_archived_tool_note_out_of_the_archive(
    app: App, bw_cli: BwCli, tmp_path: Path
):
    """Without premium bw takes an archived item it edits out of the archive and refuses to
    archive it again, so the save lands and the note is active after it. A backup without
    premium fails on the seeded vault's personal attachments, so the login's backup with
    premium after the archiving holds the vault as the write sees it, and the write reuses
    it."""
    assert app.login().status_code == 200
    app.settle()
    client = app.client
    note_id = client.get("/api/templates").json()["toolNoteId"]
    assert note_id
    Elsewhere(app, bw_cli, tmp_path).archive(note_id)
    try:
        assert app.login().status_code == 200
        app.settle()
        with without_premium(app):
            saved = client.get("/api/templates").json()
            assert saved["toolNoteId"] == note_id
            assert saved["toolNoteLeavesArchive"] is True
            template = {
                "name": "Saved without premium",
                "type": 2,
                "coordinates": [{"kind": "field", "name": "Bin label", "fieldType": 0}],
            }
            body = {**changes(add_template(template)), "revisionDate": saved["revisionDate"]}
            assert client.put("/api/templates", json=body).status_code == 202
            committed = client.post("/api/queue/commit")
            assert committed.status_code == 200
            assert committed.json()["failed"] == []
            updated = client.get("/api/templates").json()
            assert updated["toolNoteId"] == note_id
            assert updated["templates"][-1] == template
            assert updated["toolNoteLeavesArchive"] is False
            assert app.client.portal is not None
            note = app.client.portal.call(app.session.client.get_item, note_id)
            assert not note.get("archivedDate"), "the note is still archived"
            found = find_tool_note(app.session.cache, app.session.tool_note_id)
            assert found is not None
            assert found["id"] == note_id
            assert note_id in {i["id"] for i in app.session.cache.items}
            key = app.session.session_key
            assert key
            assert [n["id"] for n in tool_notes(bw_cli, key)] == [note_id]

        after = client.get("/api/templates").json()
        assert after["toolNoteId"] == note_id
        assert after["templates"][-1] == template
        key = app.session.session_key
        assert key
        assert [n["id"] for n in tool_notes(bw_cli, key)] == [note_id]
    finally:
        key = app.session.session_key
        assert key
        bw_cli.run("sync", session=key)
        if bw_cli.json("get", "item", note_id, session=key).get("archivedDate"):
            bw_cli.run("restore", "item", note_id, session=key)
