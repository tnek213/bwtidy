import asyncio
import json
from pathlib import Path

import pytest

import bwtidy.vault.cache as cache_module
from bwtidy.bw.client import BwClient
from bwtidy.db import TOOL_NOTE_ID, Database
from bwtidy.protocol import DB_FILE
from bwtidy.vault.cache import VaultCache
from bwtidy.vault.tool_note import (
    PersonalExport,
    ToolNoteError,
    ToolNoteId,
    backup_passwords,
    clear_plain_history,
    ensure_tool_note,
    find_tool_note,
    has_plain_history,
    has_plain_passwords,
    needs_history_clear,
    remove_plain_passwords,
    reprompt_on,
    turn_on_reprompt,
    without_plain_passwords,
)
from tests.support.cli_state import write_cli_state
from tests.support.fake_bw import PASSWORD, FakeBwServe
from tests.support.hooks import nothing


async def no_export() -> list[dict]:
    return []


def bootstrap(
    bw: FakeBwServe, remembered: ToolNoteId | None = None, export: PersonalExport = no_export
) -> tuple[dict, VaultCache]:
    async def go() -> tuple[dict, VaultCache]:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        note = await ensure_tool_note(client, cache, remembered or ToolNoteId(), export)
        return note, cache

    return asyncio.run(go())


def test_creates_the_note_when_missing():
    bw = FakeBwServe()
    note, cache = bootstrap(bw)
    assert len(bw.created) == 1
    posted = bw.posted[0]
    assert posted["type"] == 2
    assert posted["name"] == "bwtidy"
    assert posted["organizationId"] is None
    assert posted["secureNote"] == {"type": 0}
    assert json.loads(posted["notes"]) == {"version": 1, "templates": []}
    assert posted["fields"] == []
    assert posted["reprompt"] == 1
    assert reprompt_on(note)
    assert note == bw.created[0]
    assert note in cache.items


def test_finds_the_existing_note():
    existing = {"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None}
    bw = FakeBwServe([existing])
    note, _ = bootstrap(bw)
    assert note["id"] == "tool"
    assert bw.created == []
    assert bw.calls("POST", "/object/item") == 0


def test_ignores_a_note_named_bwtidy_inside_an_org():
    in_org = {"id": "org-note", "type": 2, "name": "bwtidy", "organizationId": "org1"}
    bw = FakeBwServe([in_org])
    note, _ = bootstrap(bw)
    assert note["id"] != "org-note"
    assert len(bw.created) == 1
    assert bw.posted[0]["organizationId"] is None


def test_ignores_a_login_named_bwtidy():
    login = {"id": "login", "type": 1, "name": "bwtidy", "organizationId": None}
    bw = FakeBwServe([login])
    note, _ = bootstrap(bw)
    assert note["id"] != "login"
    assert len(bw.created) == 1


def test_a_renamed_note_is_found_by_its_remembered_id():
    existing = {"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None}
    bw = FakeBwServe([existing])
    remembered = ToolNoteId()
    _, cache = bootstrap(bw, remembered)
    assert remembered.last_found == "tool"
    cache.items[0]["name"] = "bwtidyK"
    found = find_tool_note(cache, remembered)
    assert found is not None
    assert found["id"] == "tool"


def test_the_remembered_id_wins_over_another_note_named_bwtidy():
    renamed = {"id": "tool", "type": 2, "name": "bwtidyK", "organizationId": None}
    impostor = {"id": "other", "type": 2, "name": "bwtidy", "organizationId": None}
    bw = FakeBwServe([impostor, renamed])
    cache = VaultCache(BwClient(bw.http()), on_load=nothing)
    cache.items = [impostor, renamed]
    remembered = ToolNoteId()
    remembered.last_found = "tool"
    found = find_tool_note(cache, remembered)
    assert found is not None
    assert found["id"] == "tool"


def test_a_remembered_id_that_is_gone_falls_back_to_the_name():
    note = {"id": "new", "type": 2, "name": "bwtidy", "organizationId": None}
    cache = VaultCache(BwClient(FakeBwServe([note]).http()), on_load=nothing)
    cache.items = [note]
    remembered = ToolNoteId()
    remembered.last_found = "trashed"
    found = find_tool_note(cache, remembered)
    assert found is not None
    assert found["id"] == "new"
    assert remembered.last_found == "new"


KEPT_NOTES = json.dumps({"version": 1, "templates": [], "note": {"name": "Pass"}})


@pytest.mark.parametrize(
    ("name", "notes", "last_found"),
    [
        ("Renamed", None, "tool"),
        ("bwtidy", None, None),
        ("Pass", KEPT_NOTES, None),
    ],
    ids=["remembered-id", "exact-name", "self-name"],
)
def test_reuses_an_archived_tool_note(name: str, notes: str | None, last_found: str | None):
    bw = FakeBwServe()
    bw.archived = [
        {
            "id": "tool",
            "type": 2,
            "name": name,
            "notes": notes,
            "archivedDate": "2026-10-26T15:00:00.000Z",
        }
    ]
    remembered = ToolNoteId()
    remembered.last_found = last_found
    note, cache = bootstrap(bw, remembered)
    assert note is cache.archived[0]
    assert remembered.last_found == "tool"
    assert cache.items == []
    assert bw.calls("POST", "/object/item") == 0


@pytest.mark.parametrize(("name", "notes"), [("bwtidy", None), ("Pass", KEPT_NOTES)])
def test_an_active_match_wins_over_the_remembered_archived_note(name: str, notes: str | None):
    bw = FakeBwServe([{"id": "active", "type": 2, "name": name, "notes": notes}])
    bw.archived = [
        {"id": "tool", "type": 2, "name": "bwtidy", "archivedDate": "2026-10-26T15:00:00.000Z"}
    ]
    remembered = ToolNoteId()
    remembered.last_found = "tool"
    note, cache = bootstrap(bw, remembered)
    assert note is cache.items[0]
    assert remembered.last_found == "active"
    assert bw.calls("POST", "/object/item") == 0


def test_an_archived_note_in_the_trash_is_ignored():
    bw = FakeBwServe()
    bw.archived = [
        {
            "id": "tool",
            "type": 2,
            "name": "bwtidy",
            "archivedDate": "2026-10-26T15:00:00.000Z",
            "deletedDate": "2026-10-27T15:00:00.000Z",
        }
    ]
    remembered = ToolNoteId()
    remembered.last_found = "tool"
    note, cache = bootstrap(bw, remembered)
    assert [item["id"] for item in cache.archived_trash] == ["tool"]
    assert cache.archived == []
    assert note["id"] != "tool"
    assert bw.calls("POST", "/object/item") == 1


def test_a_note_that_kept_its_new_name_is_found_without_its_id():
    """After a reinstall bwtidy knows no id: a note whose note section holds its own name is
    the tool note, one whose section holds another name is not."""
    other = {"id": "other", "type": 2, "name": "Diary", "organizationId": None, "notes": KEPT_NOTES}
    in_org = {"id": "org", "type": 2, "name": "Pass", "organizationId": "org1", "notes": KEPT_NOTES}
    kept = {"id": "tool", "type": 2, "name": "Pass", "organizationId": None, "notes": KEPT_NOTES}
    bw = FakeBwServe([other, in_org, kept])
    remembered = ToolNoteId()
    note, _ = bootstrap(bw, remembered)
    assert note["id"] == "tool"
    assert remembered.last_found == "tool"
    assert bw.created == []


def test_a_note_named_bwtidy_comes_before_one_that_kept_its_name():
    kept = {"id": "kept", "type": 2, "name": "Pass", "organizationId": None, "notes": KEPT_NOTES}
    named = {"id": "named", "type": 2, "name": "bwtidy", "organizationId": None}
    cache = VaultCache(BwClient(FakeBwServe([kept, named]).http()), on_load=nothing)
    cache.items = [kept, named]
    found = find_tool_note(cache, ToolNoteId())
    assert found is not None
    assert found["id"] == "named"


def test_a_note_whose_section_holds_another_name_is_no_tool_note():
    stray = {"id": "stray", "type": 2, "name": "Diary", "organizationId": None, "notes": KEPT_NOTES}
    bw = FakeBwServe([stray])
    note, _ = bootstrap(bw)
    assert note["id"] != "stray"
    assert len(bw.created) == 1


def test_a_remembered_id_in_an_organization_is_not_the_tool_note():
    moved = {"id": "tool", "type": 2, "name": "bwtidy", "organizationId": "org1"}
    cache = VaultCache(BwClient(FakeBwServe([moved]).http()), on_load=nothing)
    cache.items = [moved]
    remembered = ToolNoteId()
    remembered.last_found = "tool"
    assert find_tool_note(cache, remembered) is None


def test_keep_writes_the_id_of_a_note_found_by_its_name(tmp_path: Path):
    """The remembered note is gone and another one is named bwtidy: the lookups settle on
    it, and keep (after a load) writes its id to the settings table."""
    db = Database(tmp_path / DB_FILE)
    db.set_setting(TOOL_NOTE_ID, "trashed")
    note = {"id": "new", "type": 2, "name": "bwtidy", "organizationId": None}
    cache = VaultCache(BwClient(FakeBwServe([note]).http()), on_load=nothing)
    cache.items = [note]
    remembered = ToolNoteId(db)
    remembered.keep(cache)
    assert remembered.last_found == "new"
    assert db.get_setting(TOOL_NOTE_ID) == "new"


def test_ensure_makes_no_second_note_after_a_rename(tmp_path: Path):
    db = Database(tmp_path / DB_FILE)
    bw = FakeBwServe()

    async def login() -> tuple[dict, VaultCache]:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        ## a fresh cache on the same database, as after a restart of bwtidy
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        return await ensure_tool_note(client, cache, ToolNoteId(db), no_export), cache

    first, _ = asyncio.run(login())
    assert db.get_setting(TOOL_NOTE_ID) == first["id"]
    next(i for i in bw.items if i["id"] == first["id"])["name"] = "bwtidyK"
    second, cache = asyncio.run(login())
    assert second["id"] == first["id"]
    assert len(bw.created) == 1
    assert [i["name"] for i in cache.items] == ["bwtidyK"]


def unlock_with(bw: FakeBwServe, db: Database | None = None) -> tuple[dict, VaultCache]:
    async def go() -> tuple[dict, VaultCache]:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        return await ensure_tool_note(client, cache, ToolNoteId(db), no_export), cache

    return asyncio.run(go())


def test_a_note_named_bwtidy_is_not_written():
    existing = {"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None}
    bw = FakeBwServe([existing])
    unlock_with(bw)
    assert bw.put == []
    assert bw.created == []


PLAIN_ENTRY = {"lastUsedDate": "2026-02-01T00:00:00.000Z", "password": "backup-password: x"}
OTHER_ENTRY = {"lastUsedDate": "2026-01-01T00:00:00.000Z", "password": "pin: 1234"}


def earlier_note() -> dict:
    """A tool note as an earlier version wrote it, with fields and history of the user's own."""
    return {
        "id": "tool",
        "type": 2,
        "name": "bwtidy",
        "organizationId": None,
        "notes": json.dumps({"version": 1, "templates": [{"name": "Computer"}]}),
        "reprompt": 1,
        "fields": [
            {"name": "note", "value": "keep me", "type": 0},
            {"name": "backup-password", "value": "new", "type": 1, "linkedId": None},
            {"name": "pin", "value": "1234", "type": 1},
            {"name": "older-backup-passwords", "value": json.dumps(["old", "new"]), "type": 1},
            {"name": "flag", "value": "true", "type": 2},
        ],
        "passwordHistory": [
            PLAIN_ENTRY,
            OTHER_ENTRY,
            {"lastUsedDate": "2026-01-02T00:00:00.000Z", "password": "older-backup-passwords: []"},
        ],
    }


def test_the_plain_passwords_of_an_earlier_version_read_newest_first():
    note = earlier_note()
    assert backup_passwords(note) == ["new", "old"]
    assert has_plain_passwords(note)
    assert has_plain_history(note)
    assert backup_passwords({"fields": []}) == []
    assert not has_plain_passwords({"fields": [OTHER_ENTRY]})
    assert not has_plain_history({"passwordHistory": [OTHER_ENTRY]})
    assert not has_plain_history({"passwordHistory": None})


def test_without_plain_passwords_keeps_every_other_field_entry_and_key():
    note = earlier_note()
    written = without_plain_passwords(note)
    assert written == {
        **note,
        "fields": [note["fields"][0], note["fields"][2], note["fields"][4]],
        "passwordHistory": [OTHER_ENTRY],
    }
    ## the note handed in stays as it was
    assert note == earlier_note()


def remove_from(bw: FakeBwServe) -> tuple[dict, VaultCache]:
    async def go() -> tuple[dict, VaultCache]:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        note = await remove_plain_passwords(client, cache, "tool", backup_passwords(earlier_note()))
        return note, cache

    return asyncio.run(go())


def test_removing_the_plain_passwords_leaves_bw_serve_its_history():
    """The PUT asks for the history without the plain entries. bw serve keeps the stored one
    and adds the values of the hidden fields the PUT removed."""
    bw = FakeBwServe([earlier_note()])
    bw.hidden_history = True
    note, cache = remove_from(bw)
    [(_, body)] = bw.put
    expected = without_plain_passwords(earlier_note())
    assert {**body, "revisionDate": None} == {**expected, "revisionDate": None}
    stored = bw.items[0]
    assert stored["fields"] == expected["fields"]
    assert [e["password"].split(":")[0] for e in stored["passwordHistory"]] == [
        "backup-password",
        "older-backup-passwords",
        "backup-password",
        "pin",
        "older-backup-passwords",
    ]
    assert note == stored
    assert cache.items[0] == stored


def test_removing_the_plain_passwords_puts_once():
    bw = FakeBwServe([earlier_note()])
    remove_from(bw)
    [(_, body)] = bw.put
    assert body["fields"] == without_plain_passwords(earlier_note())["fields"]
    assert body["passwordHistory"] == [OTHER_ENTRY]


CLEAR_FIELD = "bwtidy-history-clear"


def clear_in(bw: FakeBwServe, remove_first: bool = False) -> tuple[bool, VaultCache]:
    async def go() -> tuple[bool, VaultCache]:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        if remove_first:
            await remove_plain_passwords(client, cache, "tool", backup_passwords(earlier_note()))
        cleared = await clear_plain_history(client, cache, "tool")
        return cleared, cache

    return asyncio.run(go())


def test_the_migration_pushes_the_plain_entries_out_of_the_history(
    caplog: pytest.LogCaptureFixture,
):
    """A throwaway hidden field changes until bw serve has pushed every plain entry out, then
    goes again. Every other field and key stays as bw serve answered it."""
    caplog.set_level("DEBUG")
    bw = FakeBwServe([earlier_note()])
    bw.hidden_history = True
    cleared, cache = clear_in(bw, remove_first=True)
    assert cleared
    stored = bw.items[0]
    expected = without_plain_passwords(earlier_note())
    assert stored["fields"] == expected["fields"]
    assert not has_plain_history(stored)
    assert not needs_history_clear(stored)
    assert all(e["password"].startswith(f"{CLEAR_FIELD}: ") for e in stored["passwordHistory"])
    assert {k: v for k, v in stored.items() if k not in ("passwordHistory", "revisionDate")} == {
        k: v for k, v in expected.items() if k not in ("passwordHistory", "revisionDate")
    }
    assert cache.items[0] == stored
    ## the removal, one PUT that adds the field, 5 that change it and one that removes it
    assert len(bw.put) == 8
    values = [f["value"] for _, body in bw.put for f in body["fields"] if f["name"] == CLEAR_FIELD]
    assert len(values) == 6
    assert len(set(values)) == 6
    for value in values:
        assert value not in caplog.text
    assert "new" not in caplog.text.split()


def test_a_clear_history_writes_nothing():
    bw = FakeBwServe([without_plain_passwords(earlier_note())])
    bw.hidden_history = True
    cleared, _ = clear_in(bw)
    assert cleared
    assert bw.put == []


def test_a_cut_off_push_out_finishes_from_what_bw_serve_holds():
    """A run cut off midway left the throwaway field, and maybe plain entries. The next run
    goes on from there and removes the field at the end."""
    note = without_plain_passwords(earlier_note())
    note["fields"].append({"name": CLEAR_FIELD, "value": "v1", "type": 1, "linkedId": None})
    note["passwordHistory"] = [
        {"lastUsedDate": "2026-12-07T10:00:00.000Z", "password": f"{CLEAR_FIELD}: v0"},
        PLAIN_ENTRY,
    ]
    assert needs_history_clear(note)
    bw = FakeBwServe([note])
    bw.hidden_history = True
    cleared, _ = clear_in(bw)
    assert cleared
    stored = bw.items[0]
    assert not needs_history_clear(stored)
    assert stored["fields"] == without_plain_passwords(earlier_note())["fields"]
    ## 4 changes push the plain entry out of the 5, then one PUT removes the field
    assert len(bw.put) == 5


def test_a_left_throwaway_field_alone_is_removed_once():
    note = without_plain_passwords(earlier_note())
    note["fields"].append({"name": CLEAR_FIELD, "value": "v1", "type": 1, "linkedId": None})
    bw = FakeBwServe([note])
    bw.hidden_history = True
    cleared, _ = clear_in(bw)
    assert cleared
    [(_, body)] = bw.put
    assert CLEAR_FIELD not in [f["name"] for f in body["fields"]]


def test_a_history_bw_serve_does_not_shorten_stops_after_a_bound():
    """When bw serve kept the plain entries whatever changes, the push out stops and keeps
    the field for the next login."""
    bw = FakeBwServe([without_plain_passwords(earlier_note())])
    bw.items[0]["passwordHistory"] = [PLAIN_ENTRY]
    cleared, _ = clear_in(bw)
    assert not cleared
    assert len(bw.put) == 12
    assert needs_history_clear(bw.items[0])


@pytest.mark.parametrize("change", [{"organizationId": "org1"}, {"type": 1}])
def test_the_push_out_refuses_a_note_that_is_no_personal_note(change: dict):
    bw = FakeBwServe([{**without_plain_passwords(earlier_note()), **change}])
    with pytest.raises(ToolNoteError, match="not a personal secure note any more"):
        clear_in(bw)
    assert bw.put == []


@pytest.mark.parametrize("premium", [True, False])
def test_the_push_out_on_the_archived_note(premium: bool):
    """Each write is an edit like the others: without premium the first takes the note out of
    the archive."""
    bw = without_premium(
        {**without_plain_passwords(earlier_note()), "passwordHistory": [PLAIN_ENTRY]}
    )
    bw.premium = premium
    bw.hidden_history = True

    async def go() -> VaultCache:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        if not premium:
            cache.keep_unlisted(await client.get_item("tool"))
        assert await clear_plain_history(client, cache, "tool")
        return cache

    cache = asyncio.run(go())
    where = cache.archived if premium else cache.items
    [note] = [i for i in where if i["id"] == "tool"]
    assert not needs_history_clear(note)
    assert bool(note.get("archivedDate")) is premium
    assert [i["id"] for i in [*cache.items, *cache.archived]].count("tool") == 1
    ## one PUT adds the field, 5 push the single plain entry out of the 5 kept, one removes it
    assert len(bw.put) == 7


def personal_note() -> dict:
    fields = [
        {"name": "note", "value": "keep me", "type": 0},
        {"name": "backup-password", "value": "old", "type": 1},
    ]
    return {"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None, "fields": fields}


def remove_after(bw: FakeBwServe, change: dict) -> tuple[list[dict], VaultCache]:
    """Load the cache, change the note in bw serve, then remove the plain passwords."""

    async def go() -> tuple[list[dict], VaultCache]:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        cached = [dict(item) for item in cache.items]
        bw.items[0].update(change)
        with pytest.raises(ToolNoteError) as raised:
            await remove_plain_passwords(client, cache, "tool", ["old"])
        assert str(raised.value) == (
            "the bwtidy note is not a personal secure note any more, "
            "move it back to your personal vault"
        )
        return cached, cache

    return asyncio.run(go())


async def _turn_on(bw: FakeBwServe, change: dict) -> tuple[list[dict], VaultCache]:
    client = BwClient(bw.http())
    await client.unlock(PASSWORD)
    cache = VaultCache(client, on_load=nothing)
    await cache.load()
    cached = [dict(item) for item in cache.items]
    bw.items[0].update(change)
    with pytest.raises(ToolNoteError, match="not a personal secure note any more"):
        await turn_on_reprompt(client, cache, "tool")
    return cached, cache


@pytest.mark.parametrize("change", [{"organizationId": "org1"}, {"type": 1}])
def test_turn_on_reprompt_refuses_a_note_that_is_no_personal_note(change: dict):
    bw = FakeBwServe([{**personal_note(), "reprompt": 0}])
    cached, cache = asyncio.run(_turn_on(bw, change))
    assert bw.put == []
    assert bw.items[0]["reprompt"] == 0
    assert cache.items == cached


def test_reprompt_on_reads_the_reprompt_of_the_note():
    assert reprompt_on({"reprompt": 1})
    assert not reprompt_on({"reprompt": 0})
    assert not reprompt_on({})


def test_turn_on_reprompt_writes_only_the_reprompt():
    note = {
        **personal_note(),
        "object": "item",
        "notes": json.dumps({"version": 1, "templates": [{"name": "Computer"}]}),
        "folderId": "f1",
        "favorite": True,
        "secureNote": {"type": 0},
        "reprompt": 0,
        "collectionIds": [],
        "passwordHistory": [{"lastUsedDate": "2026-10-01T00:00:00.000Z", "password": "x"}],
        "attachments": [],
        "revisionDate": "2026-10-26T13:08:59.304Z",
    }
    bw = FakeBwServe([note])

    async def go() -> tuple[dict, VaultCache]:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        answered = await client.get_item("tool")
        updated = await turn_on_reprompt(client, cache, "tool")
        assert updated == cache.items[0]
        return answered, cache

    answered, cache = asyncio.run(go())
    [(item_id, body)] = bw.put
    assert item_id == "tool"
    assert body == {**answered, "reprompt": 1}
    assert cache.items[0]["reprompt"] == 1
    assert cache.items[0]["fields"] == note["fields"]


@pytest.mark.parametrize("change", [{"organizationId": "org1"}, {"type": 1}])
def test_removing_the_plain_passwords_refuses_a_note_that_is_no_personal_note(change: dict):
    bw = FakeBwServe([personal_note()])
    cached, cache = remove_after(bw, change)
    assert bw.put == []
    assert bw.items[0]["fields"] == personal_note()["fields"]
    assert cache.items == cached


ARCHIVED = "2026-10-26T15:00:00.000Z"
ACTIVE = {"id": "login-1", "type": 1, "name": "Mail", "organizationId": None}


def without_premium(note: dict) -> FakeBwServe:
    """A vault whose archived note bw does not list, as for an account without premium."""
    bw = FakeBwServe([dict(ACTIVE)])
    bw.archived = [{**note, "archivedDate": ARCHIVED}]
    bw.premium = False
    return bw


def exporting(*items: dict) -> tuple[PersonalExport, list[int]]:
    calls: list[int] = []

    async def export() -> list[dict]:
        calls.append(1)
        return [dict(i) for i in items]

    return export, calls


def test_an_unlisted_archived_note_is_found_by_its_remembered_id():
    bw = without_premium({"id": "tool", "type": 2, "name": "Renamed", "organizationId": None})
    remembered = ToolNoteId()
    remembered.last_found = "tool"
    export, calls = exporting()
    note, cache = bootstrap(bw, remembered, export)
    assert note["id"] == "tool"
    assert note["archivedDate"] == ARCHIVED
    assert calls == []
    assert [i["id"] for i in cache.archived] == ["tool"]
    assert cache.unlisted == {"tool"}
    assert remembered.last_found == "tool"
    assert bw.calls("POST", "/object/item") == 0


@pytest.mark.parametrize(
    ("name", "notes"), [("bwtidy", None), ("Pass", KEPT_NOTES)], ids=["name", "self-name"]
)
def test_an_unlisted_archived_note_is_found_through_the_export(name: str, notes: str | None):
    tool = {"id": "tool", "type": 2, "name": name, "notes": notes, "organizationId": None}
    stray = {"id": "stray", "type": 2, "name": "Diary", "notes": KEPT_NOTES}
    bw = without_premium(tool)
    export, calls = exporting(ACTIVE, stray, tool)
    remembered = ToolNoteId()
    note, cache = bootstrap(bw, remembered, export)
    assert calls == [1]
    assert note["id"] == "tool"
    assert note["archivedDate"] == ARCHIVED
    assert remembered.last_found == "tool"
    assert cache.unlisted == {"tool"}
    assert bw.calls("POST", "/object/item") == 0
    assert bw.calls("PUT", "/object/item/tool") == 0


def test_a_remembered_id_that_is_gone_falls_back_to_the_export():
    tool = {"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None}
    bw = without_premium(tool)
    export, calls = exporting(tool)
    remembered = ToolNoteId()
    remembered.last_found = "gone"
    note, _ = bootstrap(bw, remembered, export)
    assert calls == [1]
    assert note["id"] == "tool"
    assert bw.calls("POST", "/object/item") == 0


def test_an_exported_note_that_bw_serve_answers_as_active_is_not_taken():
    """An export candidate counts only once GET answers it as an archived note outside the
    trash, so an export older than the vault cannot point at another note."""
    bw = without_premium({"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None})
    bw.archived[0]["deletedDate"] = "2026-10-27T15:00:00.000Z"
    export, calls = exporting({"id": "tool", "type": 2, "name": "bwtidy"})
    note, cache = bootstrap(bw, ToolNoteId(), export)
    assert calls == [1]
    assert note["id"] != "tool"
    assert cache.unlisted == set()
    assert bw.calls("POST", "/object/item") == 1


def test_a_failed_export_stops_and_creates_nothing():
    bw = without_premium({"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None})

    async def broken() -> list[dict]:
        raise ToolNoteError("the export failed")

    with pytest.raises(ToolNoteError, match="the export failed"):
        bootstrap(bw, ToolNoteId(), broken)
    assert bw.calls("POST", "/object/item") == 0
    assert bw.put == []


def test_an_account_whose_archive_is_listed_never_exports():
    bw = FakeBwServe([dict(ACTIVE)])

    async def refused() -> list[dict]:
        raise AssertionError("exported")

    note, _ = bootstrap(bw, ToolNoteId(), refused)
    assert note["name"] == "bwtidy"
    assert bw.calls("POST", "/object/item") == 1


def test_an_active_note_without_premium_never_exports():
    bw = FakeBwServe([dict(ACTIVE), {"id": "tool", "type": 2, "name": "bwtidy"}])
    bw.premium = False

    async def refused() -> list[dict]:
        raise AssertionError("exported")

    note, cache = bootstrap(bw, ToolNoteId(), refused)
    assert note["id"] == "tool"
    assert cache.unlisted == set()


def test_a_note_named_by_the_cli_state_is_kept_without_an_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The cache gets it through bw's CLI state, and the login keeps it so that the
    fingerprint counts it (docs/spec.md, The tool note)."""
    bw = without_premium({"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None})
    write_cli_state(tmp_path, monkeypatch, bw.archived)
    export, calls = exporting()
    note, cache = bootstrap(bw, ToolNoteId(), export)
    assert note["id"] == "tool"
    assert calls == []
    assert cache.unlisted == {"tool"}
    assert cache.from_state == set()
    assert [i["id"] for i in cache.listed_archived()] == ["tool"]
    assert bw.calls("POST", "/object/item") == 0


def test_an_unlisted_archived_note_stays_in_the_cache_across_loads():
    bw = without_premium({"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None})
    export, _ = exporting({"id": "tool", "type": 2, "name": "bwtidy"})

    async def go() -> tuple[VaultCache, ToolNoteId]:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        remembered = ToolNoteId()
        await ensure_tool_note(client, cache, remembered, export)
        await cache.load()
        return cache, remembered

    cache, remembered = asyncio.run(go())
    found = find_tool_note(cache, remembered)
    assert found is not None
    assert found["id"] == "tool"
    assert found["archivedDate"] == ARCHIVED
    assert cache.unlisted == {"tool"}


def test_a_load_drops_an_unlisted_note_once_it_is_listed_or_gone():
    bw = without_premium({"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None})
    export, _ = exporting({"id": "tool", "type": 2, "name": "bwtidy"})

    async def go() -> list[set[str]]:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        await ensure_tool_note(client, cache, ToolNoteId(), export)
        bw.premium = True
        await cache.load()
        listed = set(cache.unlisted)
        bw.premium = False
        cache.keep_unlisted(bw.archived[0])
        bw.archived = []
        await cache.load()
        return [listed, set(cache.unlisted), {i["id"] for i in cache.archived}]

    assert asyncio.run(go()) == [set(), set(), set()]


def failing(bw: FakeBwServe, item_id: str) -> None:
    """bw serve answers 500 to GET /object/item/<item_id>, not its Not found."""
    bw.fail_at.add(("GET", f"/object/item/{item_id}"))
    bw.fail_status = 500


def test_a_failed_get_of_the_remembered_id_stops_and_creates_nothing():
    bw = without_premium({"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None})
    failing(bw, "tool")
    remembered = ToolNoteId()
    remembered.last_found = "tool"

    async def refused() -> list[dict]:
        raise AssertionError("exported")

    with pytest.raises(ToolNoteError, match="created no new note") as error:
        bootstrap(bw, remembered, refused)
    assert "forced failure" in str(error.value)
    assert remembered.last_found == "tool"
    assert bw.calls("POST", "/object/item") == 0
    assert bw.put == []


def test_a_failed_get_of_an_export_candidate_stops_and_creates_nothing():
    tool = {"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None}
    bw = without_premium(tool)
    failing(bw, "tool")
    export, calls = exporting(ACTIVE, tool)
    with pytest.raises(ToolNoteError, match="created no new note"):
        bootstrap(bw, ToolNoteId(), export)
    assert calls == [1]
    assert bw.calls("POST", "/object/item") == 0
    assert bw.put == []


def test_an_empty_archived_answer_right_after_a_sync_is_asked_again(
    monkeypatch: pytest.MonkeyPatch,
):
    """Without premium archived=true answers the active items, but right after a sync bw
    serve can answer an empty list for a moment. Taken at its word, that is an account with
    premium and an empty archive, and the login would create a second note."""
    monkeypatch.setattr(cache_module, "EMPTY_LIST_DELAY", 0)
    bw = without_premium({"id": "tool", "type": 2, "name": "bwtidy", "organizationId": None})
    remembered = ToolNoteId()
    remembered.last_found = "tool"

    async def go() -> tuple[dict, int]:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        bw.empty_lists_after_sync = 2
        await client.sync()
        note = await ensure_tool_note(client, cache, remembered, no_export)
        return note, bw.calls("GET", "/list/object/items")

    note, lists = asyncio.run(go())
    assert note["id"] == "tool"
    assert bw.calls("POST", "/object/item") == 0
    ## the load's four lists, then two empty archived answers and the settled one
    assert lists == 7


def test_an_account_with_premium_and_an_empty_archive_waits_out_the_retries_once(
    monkeypatch: pytest.MonkeyPatch,
):
    """An empty archive of an account with premium stays empty, so after the retries the
    login creates the note and never exports."""
    monkeypatch.setattr(cache_module, "EMPTY_LIST_DELAY", 0)
    bw = FakeBwServe([dict(ACTIVE)])

    async def refused() -> list[dict]:
        raise AssertionError("exported")

    note, _ = bootstrap(bw, ToolNoteId(), refused)
    assert note["name"] == "bwtidy"
    assert bw.calls("POST", "/object/item") == 1


@pytest.mark.parametrize("premium", [True, False])
def test_removing_the_plain_passwords_of_the_archived_note(premium: bool):
    """With premium the write leaves the note archived. Without premium bw takes it out of
    the archive, and the cache holds it among the active items then."""
    bw = without_premium(personal_note())
    bw.premium = premium

    async def go() -> VaultCache:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        if not premium:
            cache.keep_unlisted(await client.get_item("tool"))
        await remove_plain_passwords(client, cache, "tool", ["old"])
        return cache

    cache = asyncio.run(go())
    [(item_id, _)] = bw.put
    assert item_id == "tool"
    where = cache.archived if premium else cache.items
    [note] = [i for i in where if i["id"] == "tool"]
    assert bool(note.get("archivedDate")) is premium
    assert [i["id"] for i in [*cache.items, *cache.archived]].count("tool") == 1
    assert cache.unlisted == set()
    assert len(bw.created) == 0


@pytest.mark.parametrize("premium", [True, False])
def test_turn_on_reprompt_on_the_archived_note(premium: bool):
    """Like the removal of the plain passwords: without premium bw takes the note out of the
    archive."""
    bw = without_premium({**personal_note(), "reprompt": 0})
    bw.premium = premium

    async def go() -> VaultCache:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        if not premium:
            cache.keep_unlisted(await client.get_item("tool"))
        await turn_on_reprompt(client, cache, "tool")
        return cache

    cache = asyncio.run(go())
    [(item_id, body)] = bw.put
    assert item_id == "tool"
    assert body["reprompt"] == 1
    where = cache.archived if premium else cache.items
    [note] = [i for i in where if i["id"] == "tool"]
    assert note["reprompt"] == 1
    assert bool(note.get("archivedDate")) is premium
    assert [i["id"] for i in [*cache.items, *cache.archived]].count("tool") == 1
    assert cache.unlisted == set()
