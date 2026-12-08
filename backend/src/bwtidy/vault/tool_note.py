"""The `bwtidy` secure note in the personal vault (see docs/explanation/tool-note.md)."""

import json
import logging
import secrets
import sqlite3
from collections.abc import Awaitable, Callable
from typing import Any

from bwtidy.bw import BwClient, BwError, BwNotFound, BwUnavailable
from bwtidy.db import TOOL_NOTE_ID, Database
from bwtidy.sections import SECTIONS_VERSION, dump_sections
from bwtidy.sections.note import expected_name
from bwtidy.vault.cache import VaultCache, list_until

log = logging.getLogger(__name__)

TOOL_NOTE_NAME = "bwtidy"
## the hidden fields where earlier versions kept the master password in plain, and the older
## ones of an unfinished re-encryption as a JSON list. The first login of this version uses
## them once and removes them (docs/explanation/tool-note.md, What it holds)
BACKUP_PASSWORD_FIELD = "backup-password"
OLDER_PASSWORDS_FIELD = "older-backup-passwords"
PLAIN_PASSWORD_FIELDS = (BACKUP_PASSWORD_FIELD, OLDER_PASSWORDS_FIELD)
## a throwaway hidden field whose value changes until bw serve has pushed the entries of the
## plain fields out of the note's password history, then goes again
HISTORY_CLEAR_FIELD = "bwtidy-history-clear"
## Bitwarden keeps the newest 5 history entries: one PUT adds the field, 5 push 5 entries out
## and one removes it. The rest is room for a history bw serve keeps longer
HISTORY_CLEAR_WRITES = 12
HIDDEN_FIELD = 1
SECURE_NOTE = 2
## the item's "Master password re-prompt": the Bitwarden apps ask for the master password
## before they show the item, bw serve does not
REPROMPT_ON = 1
NOT_PERSONAL = (
    "the bwtidy note is not a personal secure note any more, move it back to your personal vault"
)

## the login's error when bw serve failed to answer an item that may be the archived tool note
GET_FAILED = (
    "bwtidy cannot find its note: Bitwarden lists no archived items for this account and bw "
    "serve failed to answer an item that may be the note ({reason}). bwtidy created no new "
    "note. Try to log in again"
)


class ToolNoteError(Exception):
    """The tool note cannot be found or written at the unlock, the message says why."""


def _personal_note(item: dict[str, Any]) -> bool:
    return item.get("type") == SECURE_NOTE and item.get("organizationId") is None


class ToolNoteId:
    """The tool note's id, in RAM and in the settings table, so a rename of the note cannot
    lose it (see find_tool_note).

    The lookups read and set last_found, the id they last found, kept across loads and
    sessions. keep sets it to the stored id while it holds none and writes
    back the id the lookups settled on when it changed: at the unlock (ensure_tool_note) and
    after every load of the vault, the only times another note can become the tool note.
    Without a database (tests) the id lives in RAM only. Only the id, never a vault value.
    """

    def __init__(self, db: Database | None = None) -> None:
        self._db = db
        ## the id as the settings table holds it, as far as this process knows
        self._stored: str | None = None
        self.last_found: str | None = None

    def keep(self, cache: VaultCache) -> None:
        if self.last_found is None:
            self.last_found = self._stored = self._read()
        found = tool_note_id(cache, self)
        if found is not None and found != self._stored:
            self._stored = found
            self._write(found)

    def _read(self) -> str | None:
        if self._db is None:
            return None
        try:
            return self._db.get_setting(TOOL_NOTE_ID)
        except (OSError, sqlite3.Error) as error:
            log.warning("Could not read the setting %s: %s", TOOL_NOTE_ID, error)
            return None

    def _write(self, value: str) -> None:
        if self._db is None:
            return
        try:
            self._db.set_setting(TOOL_NOTE_ID, value)
        except (OSError, sqlite3.Error) as error:
            log.warning("Could not save the setting %s: %s", TOOL_NOTE_ID, error)


def _candidates(items: list[dict[str, Any]], last: str | None) -> list[dict[str, Any]]:
    """The personal secure notes of the list that can be the tool note, in the lookup's order:
    the remembered id, then the name bwtidy, then a note that names itself."""
    notes = [i for i in items if _personal_note(i)]
    by_id = [i for i in notes if last and i.get("id") == last]
    by_name = [i for i in notes if i.get("name") == TOOL_NOTE_NAME]
    by_own_name = [i for i in notes if claims_own_name(i)]
    return [*by_id, *by_name, *by_own_name]


def find_tool_note(cache: VaultCache, remembered: ToolNoteId) -> dict[str, Any] | None:
    """The tool note in the active cache first, then the archived cache.

    In each list the remembered id comes first, whatever the note is named now, then the name
    bwtidy, then a note that names itself (see claims_own_name). Remember the id of the first
    match so a later rename cannot lose it. Return None when neither list has a match.
    """
    for items in (cache.items, cache.archived):
        found = _candidates(items, remembered.last_found)
        if found:
            note = found[0]
            if note.get("id"):
                remembered.last_found = note["id"]
            return note
    return None


def claims_own_name(item: dict[str, Any]) -> bool:
    """Whether the item's notes give its own name as the tool note's expected name: a tool
    note that kept a new name (docs/explanation/tool-note.md, Renaming the note)."""
    name = item.get("name")
    return bool(name) and name != TOOL_NOTE_NAME and expected_name(item.get("notes")) == name


def tool_note_id(cache: VaultCache, remembered: ToolNoteId) -> str | None:
    """The id of the tool note, None when the cache has none (or it has no id)."""
    note = find_tool_note(cache, remembered)
    return note.get("id") if note else None


def new_tool_note() -> dict[str, Any]:
    return {
        "organizationId": None,
        "collectionIds": None,
        "folderId": None,
        "type": SECURE_NOTE,
        "name": TOOL_NOTE_NAME,
        "notes": dump_sections({"version": SECTIONS_VERSION, "templates": []}),
        "favorite": False,
        "fields": [],
        "secureNote": {"type": 0},
        "reprompt": REPROMPT_ON,
    }


## the personal export's items, the archived ones among them (a ToolNoteError when it fails)
PersonalExport = Callable[[], Awaitable[list[dict[str, Any]]]]


def _eligible_archived(item: dict[str, Any]) -> bool:
    return _personal_note(item) and bool(item.get("archivedDate")) and not item.get("deletedDate")


async def _get_archived(client: BwClient, item_id: str) -> dict[str, Any] | None:
    """The item by id when it is an archived personal secure note outside the trash, None
    when it is not or bw serve knows no such item.

    Any other error of bw serve raises ToolNoteError: taking it for a missing note would make
    the login create a second one.
    """
    try:
        item = await client.get_item(item_id)
    except BwNotFound:
        return None
    except BwUnavailable:
        raise
    except BwError as error:
        log.warning("Could not get the item %s to look for the bwtidy note: %s", item_id, error)
        raise ToolNoteError(GET_FAILED.format(reason=error)) from None
    return item if item.get("id") == item_id and _eligible_archived(item) else None


async def _archive_unlisted(client: BwClient, cache: VaultCache) -> bool:
    """Whether the archived listing can lack an archived item: bw answered archived=true
    with items that are not archived (an account without premium), or answered nothing
    while the vault lists no active item either.

    Right after a sync bw serve can answer an empty list for a moment (list_items_settled).
    Without premium it answers the active items, so while the vault lists some an empty
    answer is asked again before it counts as an empty archive.
    """
    answer = await list_until(client.archived_answer, lambda found: bool(found) or not cache.items)
    if not answer:
        return not cache.items
    return not all(i.get("archivedDate") for i in answer)


async def _find_unlisted(
    client: BwClient, cache: VaultCache, remembered: ToolNoteId, personal_export: PersonalExport
) -> dict[str, Any] | None:
    """The archived tool note that no listing holds: by the remembered id first, then by the
    lookup's order over the personal export, each candidate got by id to make sure it is an
    archived note outside the trash."""
    if remembered.last_found:
        note = await _get_archived(client, remembered.last_found)
        if note is not None:
            return note
    active = {i.get("id") for i in cache.items}
    exported = [i for i in await personal_export() if i.get("id") not in active]
    for candidate in _candidates(exported, None):
        note = await _get_archived(client, candidate["id"])
        if note is not None:
            return note
    return None


async def ensure_tool_note(
    client: BwClient,
    cache: VaultCache,
    remembered: ToolNoteId,
    personal_export: PersonalExport,
) -> dict[str, Any]:
    """Return the tool note from the loaded cache, creating it in bw serve when missing.

    Create a note only when neither the active nor the archived lookup finds one. When bw
    lists no archived item (an account without premium) the archived note is looked for by
    the remembered id and in the personal export first, and kept in the cache across loads.
    A failed export, or a get by id that fails for another reason than an unknown id, raises
    ToolNoteError and creates nothing. The id of the note is remembered either way.
    """
    remembered.keep(cache)
    note = find_tool_note(cache, remembered)
    if note is not None and note.get("id") in cache.from_state:
        ## found through bw's CLI state, which the fingerprint leaves out, while bwtidy's saves
        ## to the note must change it
        cache.keep_unlisted(note)
    if note is None and await _archive_unlisted(client, cache):
        note = await _find_unlisted(client, cache, remembered, personal_export)
        if note is not None:
            cache.keep_unlisted(note)
            log.info("Found the archived bwtidy note that bw does not list")
    if note is None:
        note = await client.create_item(new_tool_note())
        cache.items.append(note)
    remembered.keep(cache)
    return note


def backup_password(note: dict[str, Any]) -> str | None:
    """The value of an earlier version's backup-password field, None without one."""
    for field in note.get("fields") or []:
        if field.get("name") == BACKUP_PASSWORD_FIELD:
            value = field.get("value")
            return value if isinstance(value, str) else None
    return None


def _older_passwords(note: dict[str, Any]) -> list[str]:
    for field in note.get("fields") or []:
        if field.get("name") == OLDER_PASSWORDS_FIELD:
            try:
                listed = json.loads(field.get("value") or "[]")
            except (TypeError, ValueError):
                return []
            if not isinstance(listed, list):
                return []
            return [value for value in listed if isinstance(value, str)]
    return []


def backup_passwords(note: dict[str, Any]) -> list[str]:
    """The master passwords an earlier version kept in the note, newest first: the
    backup-password field, then the JSON list of older-backup-passwords. Empty without them."""
    newest = backup_password(note)
    passwords = [] if newest is None else [newest]
    for password in _older_passwords(note):
        if password not in passwords:
            passwords.append(password)
    return passwords


def has_plain_passwords(note: dict[str, Any]) -> bool:
    """Whether the note still has a field where an earlier version kept a master password."""
    return any(f.get("name") in PLAIN_PASSWORD_FIELDS for f in note.get("fields") or [])


def _plain_history(entry: dict[str, Any]) -> bool:
    ## a Bitwarden client adds "NAME: VALUE" of a hidden field it sees changed or removed
    value = entry.get("password")
    return isinstance(value, str) and any(
        value.startswith(f"{name}: ") for name in PLAIN_PASSWORD_FIELDS
    )


def has_plain_history(note: dict[str, Any]) -> bool:
    """Whether the note's password history holds a value of those fields."""
    return any(_plain_history(entry) for entry in note.get("passwordHistory") or [])


def _has_clear_field(note: dict[str, Any]) -> bool:
    return any(f.get("name") == HISTORY_CLEAR_FIELD for f in note.get("fields") or [])


def needs_history_clear(note: dict[str, Any]) -> bool:
    """Whether the note's history still holds a value of the plain fields, or a cut-off push
    out left its throwaway field (see clear_plain_history)."""
    return has_plain_history(note) or _has_clear_field(note)


def _with_clear_value(note: dict[str, Any]) -> dict[str, Any]:
    """A copy of the note whose throwaway field holds a new random value, added at the end
    when the note has none."""
    value = secrets.token_urlsafe(32)
    fields = [
        {**f, "value": value} if f.get("name") == HISTORY_CLEAR_FIELD else dict(f)
        for f in note.get("fields") or []
    ]
    if not _has_clear_field(note):
        fields.append(
            {"name": HISTORY_CLEAR_FIELD, "value": value, "type": HIDDEN_FIELD, "linkedId": None}
        )
    return {**note, "fields": fields}


def _without_clear_field(note: dict[str, Any]) -> dict[str, Any]:
    fields = [dict(f) for f in note.get("fields") or [] if f.get("name") != HISTORY_CLEAR_FIELD]
    return {**note, "fields": fields}


def without_plain_passwords(note: dict[str, Any]) -> dict[str, Any]:
    """A copy of the note without those fields and without their entries in the password
    history. Every other field, entry and key stays as it was."""
    fields = [
        dict(f) for f in note.get("fields") or [] if f.get("name") not in PLAIN_PASSWORD_FIELDS
    ]
    changed = {**note, "fields": fields}
    history = note.get("passwordHistory")
    if history:
        changed["passwordHistory"] = [dict(e) for e in history if not _plain_history(e)]
    return changed


def reprompt_on(note: dict[str, Any]) -> bool:
    """Whether the note has the master password re-prompt on."""
    return note.get("reprompt") == REPROMPT_ON


async def _write_note(
    client: BwClient,
    cache: VaultCache,
    note_id: str,
    change: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """GET the full note, PUT back change's copy of it and put bw serve's answer in the cache.

    Raises ToolNoteError, and writes nothing, when the note is no personal secure note any more
    (moved into an organization since the cache load, say).
    """
    return await _put_note(client, cache, note_id, change(await _get_note(client, note_id)))


async def _get_note(client: BwClient, note_id: str) -> dict[str, Any]:
    full = await client.get_item(note_id)
    if not _personal_note(full):
        raise ToolNoteError(NOT_PERSONAL)
    return full


async def _put_note(
    client: BwClient, cache: VaultCache, note_id: str, changed: dict[str, Any]
) -> dict[str, Any]:
    updated = await client.put_item(note_id, changed)
    if not isinstance(updated, dict):
        updated = changed
    cache.replace_item(note_id, updated)
    return updated


async def remove_plain_passwords(
    client: BwClient, cache: VaultCache, note_id: str, passwords: list[str]
) -> dict[str, Any]:
    """Remove the fields where an earlier version kept a master password: GET the full note,
    PUT it without them.

    bw serve keeps the note's password history as it is stored, whatever the PUT sends, and
    adds the old value of each hidden field it sees removed (docs/explanation/tool-note.md,
    What it holds), so clear_plain_history has to follow. The note in the cache is replaced by what
    bw serve answered. Raises ToolNoteError, and writes nothing, when the note is no personal
    secure note any more.
    """

    def remove(full: dict[str, Any]) -> dict[str, Any]:
        if backup_passwords(full) != passwords:
            raise ToolNoteError("The bwtidy note changed during the migration. Log in again.")
        return without_plain_passwords(full)

    return await _write_note(client, cache, note_id, remove)


async def clear_plain_history(client: BwClient, cache: VaultCache, note_id: str) -> bool:
    """Push the entries of the plain fields out of the note's password history.

    bw serve cannot remove a history entry, but it keeps only the newest 5 and adds one for
    each hidden field whose value changes. So a throwaway hidden field gets a new random value
    per PUT until the history holds no entry of the plain fields, then goes again. The user's
    own entries go too. Each write GETs the full note first, so a run cut off midway goes on
    from what bw serve holds at the next login. Returns whether the history came out clear,
    after at most HISTORY_CLEAR_WRITES writes. Raises ToolNoteError, and writes nothing more,
    when the note is no personal secure note any more.
    """
    for _ in range(HISTORY_CLEAR_WRITES):
        full = await _get_note(client, note_id)
        if not has_plain_history(full):
            if _has_clear_field(full):
                await _put_note(client, cache, note_id, _without_clear_field(full))
            return True
        await _put_note(client, cache, note_id, _with_clear_value(full))
    log.warning("The bwtidy note's password history still holds an earlier master password")
    return False


async def turn_on_reprompt(client: BwClient, cache: VaultCache, note_id: str) -> dict[str, Any]:
    """Turn on the note's master password re-prompt: GET the full note, PUT it with reprompt
    on and every other key as bw serve answered it.

    The note in the cache is replaced by what bw serve answered. Raises ToolNoteError, and
    writes nothing, when the note is no personal secure note any more.
    """
    return await _write_note(client, cache, note_id, lambda full: {**full, "reprompt": REPROMPT_ON})
