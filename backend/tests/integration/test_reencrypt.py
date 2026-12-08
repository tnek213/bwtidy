"""The backups and the tool note across an upgrade and a master password change, against a real
bw serve and Vaultwarden (docs/explanation/login.md, The backups after a master password change).

The upgrade tests set the account up as an earlier version left it: the master password in
plain in the note's field backup-password (written through the CLI, which also puts earlier
values into the note's password history) and no generations in the account's state. The last
test changes the dev account's master password for real and back. Nothing here prints an item
or a password.
"""

import base64
import contextlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from support.app import App, change_password, cli_login, tool_notes
from support.cli import EMAIL, PASSWORD, SERVER, BwCli

from bwtidy.backups.crypto import decrypt_backup, write_encrypted
from bwtidy.backups.files import BackupError
from bwtidy.db import BACKUP_GENERATION, BACKUP_GENERATIONS, Database
from bwtidy.protocol import DB_FILE, REQUEST_HEADER
from bwtidy.vault.tool_note import (
    BACKUP_PASSWORD_FIELD,
    OLDER_PASSWORDS_FIELD,
    find_tool_note,
    has_plain_history,
    has_plain_passwords,
)
from tests.support.master_password import ChangeFailed, change_master_password

pytestmark = pytest.mark.integration

## the pretend older master password, dev only
OTHER = "bwtidy-dev-password-0"
## the master password the last test changes to and back from, dev only
CHANGED = "bwtidy-dev-password-2"
CORRUPT = "20200101T000000Z.zip.age"
UNLOCKED = {
    "state": "unlocked",
    "mcpEnabled": False,
    "mcpToken": False,
    "bwLogin": {"loggedIn": True, "server": SERVER, "email": EMAIL},
}
HEADERS = {REQUEST_HEADER: "1"}


def write_plain_fields(bw_cli: BwCli, note_id: str, *values: str) -> None:
    """Write backup-password through the CLI, once per value in turn, as an earlier version
    did at each master password change: bw puts each value it replaces in the history."""
    key = bw_cli.unlock()
    try:
        for value in values:
            item = bw_cli.json("get", "item", note_id, session=key)
            fields = [f for f in item.get("fields") or [] if f["name"] != BACKUP_PASSWORD_FIELD]
            fields.append({"name": BACKUP_PASSWORD_FIELD, "value": value, "type": 1})
            item["fields"] = fields
            encoded = base64.b64encode(json.dumps(item).encode()).decode()
            bw_cli.run("edit", "item", note_id, encoded, session=key)
    finally:
        bw_cli.run("lock")


def forget_generations(app: App) -> None:
    """The account's state as an earlier version left it: no generations of the backups."""
    db = Database(app.data_dir / DB_FILE)
    try:
        db.delete_setting(BACKUP_GENERATION)
        db.delete_setting(BACKUP_GENERATIONS)
    finally:
        db.close()


def note_in_bw(app: App, bw_cli: BwCli) -> dict:
    key = app.session.session_key
    assert key
    [note] = tool_notes(bw_cli, key)
    return note


def old_backups(app: App) -> list[str]:
    response = app.client.get("/api/backups")
    assert response.status_code == 200
    return [b["name"] for b in response.json() if b["old"]]


def fresh_backup(app: App) -> tuple[Path, str]:
    """The backup directory emptied but for one backup taken by hand now."""
    app.settle()
    directory = app.data_dir / "backups"
    for path in directory.iterdir():
        path.unlink()
    response = app.client.post("/api/backups")
    assert response.status_code == 201, response.text
    return directory, response.json()["name"]


def no_plain_field(note: dict) -> bool:
    return not has_plain_passwords(note)


def plain_names(note: dict) -> dict:
    """Where the note holds a plain password, by field name only, never a value."""
    plain = (BACKUP_PASSWORD_FIELD, OLDER_PASSWORDS_FIELD)
    history = [e.get("password") or "" for e in note.get("passwordHistory") or []]
    return {
        "fields": [f["name"] for f in note.get("fields") or [] if f["name"] in plain],
        "history": [n for n in plain for e in history if e.startswith(f"{n}: ")],
        "entries": len(history),
    }


def test_an_upgrade_of_an_account_whose_backups_open_shows_nothing(app: App, bw_cli: BwCli):
    assert app.login().status_code == 200
    _, name = fresh_backup(app)
    note = find_tool_note(app.session.cache, app.session.tool_note_id)
    assert note is not None
    assert app.client.delete("/api/session").status_code == 204
    write_plain_fields(bw_cli, note["id"], OTHER, PASSWORD)
    forget_generations(app)

    response = app.login()
    assert response.status_code == 200
    assert response.json() == UNLOCKED
    assert app.client.get("/api/session").json() == UNLOCKED
    assert old_backups(app) == []
    stored = note_in_bw(app, bw_cli)
    assert stored["fields"] in ([], None)
    ## compared into a bool, so a failure never prints a password
    clean = no_plain_field(stored)
    assert clean, f"the note still holds a plain master password: {plain_names(stored)}"
    assert json.loads(stored["notes"])["version"] == 1
    assert stored["reprompt"] == 1
    cached = find_tool_note(app.session.cache, app.session.tool_note_id)
    assert cached is not None
    cached_clean = no_plain_field(cached)
    assert cached_clean, f"the cached note holds a plain master password: {plain_names(cached)}"
    assert decrypt_backup(app.data_dir / "backups" / name, PASSWORD)

    ## a second login writes nothing
    revision = stored["revisionDate"]
    assert app.login().json() == UNLOCKED
    assert note_in_bw(app, bw_cli)["revisionDate"] == revision


def test_the_migration_leaves_no_plain_password_in_the_history(app: App, bw_cli: BwCli):
    """bw serve's PUT replaces the history it is sent with the stored one, and adds the value of
    each hidden field it removes (updateModelfromExistingCipher of the Bitwarden clients). So the
    migration pushes the entries out with a throwaway hidden field, then removes it."""
    assert app.login().status_code == 200
    note = find_tool_note(app.session.cache, app.session.tool_note_id)
    assert note is not None
    assert app.client.delete("/api/session").status_code == 204
    write_plain_fields(bw_cli, note["id"], OTHER, PASSWORD)
    assert app.login().status_code == 200
    stored = note_in_bw(app, bw_cli)
    assert no_plain_field(stored)
    clean = not has_plain_history(stored)
    assert clean, f"the note's history holds a plain master password: {plain_names(stored)}"
    assert stored["fields"] in ([], None)
    assert json.loads(stored["notes"])["version"] == 1
    assert stored["reprompt"] == 1

    ## a second login finds nothing to clear and writes nothing
    revision = stored["revisionDate"]
    assert app.login().json() == UNLOCKED
    assert note_in_bw(app, bw_cli)["revisionDate"] == revision


def remove_plain_fields_by_hand(bw_cli: BwCli, note_id: str) -> None:
    """Remove backup-password through the CLI, as a user might in a vault app: the field goes,
    its value stays in the history."""
    key = bw_cli.unlock()
    try:
        item = bw_cli.json("get", "item", note_id, session=key)
        item["fields"] = [f for f in item.get("fields") or [] if f["name"] != BACKUP_PASSWORD_FIELD]
        encoded = base64.b64encode(json.dumps(item).encode()).decode()
        bw_cli.run("edit", "item", note_id, encoded, session=key)
    finally:
        bw_cli.run("lock")


def test_a_login_clears_plain_entries_the_history_holds_alone(app: App, bw_cli: BwCli):
    """The note has no plain field any more, only its history holds one: the listing the login
    reads carries the history, and the login pushes the entries out."""
    assert app.login().status_code == 200
    note = find_tool_note(app.session.cache, app.session.tool_note_id)
    assert note is not None
    assert app.client.delete("/api/session").status_code == 204
    write_plain_fields(bw_cli, note["id"], OTHER)
    remove_plain_fields_by_hand(bw_cli, note["id"])
    assert app.login().json() == UNLOCKED
    stored = note_in_bw(app, bw_cli)
    clean = no_plain_field(stored) and not has_plain_history(stored)
    assert clean, f"the note holds a plain master password: {plain_names(stored)}"
    assert stored["fields"] in ([], None)


def test_the_migration_reencrypts_with_the_plain_password_of_an_earlier_version(
    app: App, bw_cli: BwCli
):
    """The note says OTHER, a backup is in OTHER and a file opens with no password."""
    assert app.login().status_code == 200
    directory, name = fresh_backup(app)
    plaintext = decrypt_backup(directory / name, PASSWORD)
    write_encrypted(directory, name, plaintext, OTHER)
    (directory / CORRUPT).write_bytes(b"not an age file")
    note = find_tool_note(app.session.cache, app.session.tool_note_id)
    assert note is not None
    assert app.client.delete("/api/session").status_code == 204
    write_plain_fields(bw_cli, note["id"], OTHER)
    forget_generations(app)

    response = app.login()
    assert response.status_code == 200
    report = {"done": 1, "failed": [CORRUPT]}
    assert response.json() == {**UNLOCKED, "backupReencryption": report}
    assert app.client.get("/api/session").json()["backupReencryption"] == report
    with zipfile.ZipFile(io.BytesIO(decrypt_backup(directory / name, PASSWORD))) as archive:
        assert archive.testzip() is None
        assert "raw/items.json" in archive.namelist()
    with pytest.raises(BackupError):
        decrypt_backup(directory / name, OTHER)
    assert (directory / CORRUPT).read_bytes() == b"not an age file"
    assert old_backups(app) == [CORRUPT]
    stored = note_in_bw(app, bw_cli)
    names = [f["name"] for f in stored.get("fields") or []]
    assert BACKUP_PASSWORD_FIELD not in names
    assert OLDER_PASSWORDS_FIELD not in names
    clean = no_plain_field(stored)
    assert clean, "the note still holds a plain master password"

    assert app.client.delete("/api/session").status_code == 204
    assert app.login().json() == UNLOCKED
    assert old_backups(app) == [CORRUPT]


def test_a_changed_master_password_and_the_earlier_one_given_through_the_route(
    app: App, bw_cli: BwCli
):
    assert app.login().status_code == 200
    directory, name = fresh_backup(app)
    try:
        answer = change_password(app, PASSWORD, CHANGED)
        assert answer.status_code == 200, answer.text
        assert answer.json() == {**UNLOCKED, "askPreviousPassword": True}
        app.settle()
        ## the backups taken before the change are old, those after it are not
        old = old_backups(app)
        assert name in old
        for path in directory.iterdir():
            password = PASSWORD if path.name in old else CHANGED
            ## nothing was re-encrypted on its own
            assert decrypt_backup(path, password)

        wrong = app.client.post(
            "/api/backups/earlier-password", json={"password": OTHER}, headers=HEADERS
        )
        assert wrong.status_code == 422
        given = app.client.post(
            "/api/backups/earlier-password", json={"password": PASSWORD}, headers=HEADERS
        )
        assert given.status_code == 200, given.text
        assert given.json() == {"reencrypted": len(old), "left": 0}
        assert "askPreviousPassword" not in app.client.get("/api/session").json()
        for path in directory.iterdir():
            assert decrypt_backup(path, CHANGED)
        with pytest.raises(BackupError):
            decrypt_backup(directory / name, PASSWORD)
        stored = note_in_bw(app, bw_cli)
        clean = no_plain_field(stored)
        assert clean, "the note holds a plain master password"
    finally:
        restore_password(app, bw_cli)
    assert app.login().status_code == 200


def restore_password(app: App, bw_cli: BwCli) -> None:
    """Change the dev account's master password back, whatever state the test left."""
    if app.state() != "unlocked":
        app.login(CHANGED)
    app.client.post("/api/bw-logout", headers=HEADERS)
    try:
        ## refused when the test failed before its change
        with contextlib.suppress(ChangeFailed):
            change_master_password(EMAIL, CHANGED, PASSWORD)
    finally:
        if bw_cli.json("status")["status"] == "unauthenticated":
            assert cli_login(app, PASSWORD).status_code == 200
