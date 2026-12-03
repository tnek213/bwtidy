"""VaultCache.load (vault/cache.py): the items in the trash and the archived ones, also of an
account without premium, whose listings leave out every archived item, and the unlisted
archived items that every load gets again by id."""

import asyncio
import logging
from pathlib import Path
from typing import Any, cast

import pytest

from bwtidy.backups.keeper import BackupKeeper
from bwtidy.bw.client import BwClient
from bwtidy.vault.cache import VaultCache
from tests.support.cli_state import write_cli_state
from tests.support.fake_bw import PASSWORD, FakeBwServe
from tests.support.hooks import nothing

ARCHIVED_TRASHED = {
    "id": "item-archived-trashed",
    "name": "Old phone",
    "archivedDate": "2026-10-21T10:00:00.000Z",
    "deletedDate": "2026-10-22T10:00:00.000Z",
}
TRASHED = {"id": "item-trashed", "name": "Old card", "deletedDate": "2026-10-22T10:00:00.000Z"}


def loaded(bw: FakeBwServe) -> VaultCache:
    async def go() -> VaultCache:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        return cache

    return asyncio.run(go())


def fake(premium: bool) -> FakeBwServe:
    bw = FakeBwServe()
    bw.premium = premium
    bw.trashed = [TRASHED]
    bw.archived = [ARCHIVED_TRASHED]
    return bw


def test_an_archived_item_in_the_trash_of_an_account_without_premium_is_in_the_trash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """No listing has it without premium, but bw's CLI state names it and a GET answers it."""
    write_cli_state(tmp_path, monkeypatch, [TRASHED, ARCHIVED_TRASHED])
    bw = fake(premium=False)
    cache = loaded(bw)
    assert cache.trash_ids == {"item-trashed", "item-archived-trashed"}
    assert cache.archived_trash == [ARCHIVED_TRASHED]
    assert cache.trashed == [TRASHED]
    assert bw.calls("GET", "/object/item/item-archived-trashed") == 1


def test_an_account_with_premium_takes_the_listing_and_gets_nothing_by_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    write_cli_state(tmp_path, monkeypatch, [TRASHED, ARCHIVED_TRASHED])
    bw = fake(premium=True)
    cache = loaded(bw)
    assert cache.trash_ids == {"item-trashed", "item-archived-trashed"}
    assert cache.archived_trash == [ARCHIVED_TRASHED]
    assert bw.calls("GET", "/object/item/item-archived-trashed") == 0


def test_a_named_item_bw_serve_no_longer_has_archived_in_the_trash_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The CLI state can lag behind bw serve: what a GET answers counts."""
    write_cli_state(tmp_path, monkeypatch, [ARCHIVED_TRASHED])
    bw = fake(premium=False)
    bw.archived = [{**ARCHIVED_TRASHED, "deletedDate": None}]
    cache = loaded(bw)
    assert cache.trash_ids == {"item-trashed"}
    assert cache.archived_trash == []


SHELVED = {
    "id": "item-shelved",
    "name": "Old router",
    "revisionDate": "2026-10-20T10:00:00.000Z",
    "archivedDate": "2026-10-21T10:00:00.000Z",
}


def fingerprint_of(cache: VaultCache, tmp_path: Path) -> str:
    keeper = BackupKeeper(
        cast(Any, None), cache, tmp_path, "bw", cast(Any, None), queue_in_use=lambda _: None
    )
    return keeper.vault_fingerprint()


def test_an_archived_item_of_an_account_without_premium_is_among_the_archived_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """No listing has it without premium, but bw's CLI state names it and a GET answers it.
    The fingerprint leaves it out like a backup does, so it stays as without the CLI state."""
    monkeypatch.delenv("BITWARDENCLI_APPDATA_DIR", raising=False)
    bw = fake(premium=False)
    bw.archived.append(dict(SHELVED))
    before = loaded(bw)
    assert before.archived == []
    write_cli_state(tmp_path / "appdata", monkeypatch, [TRASHED, ARCHIVED_TRASHED, SHELVED])
    cache = loaded(bw)
    assert cache.archived == [SHELVED]
    assert cache.archived_by_id() == {"item-shelved": SHELVED}
    assert cache.from_state == {"item-shelved", "item-archived-trashed"}
    assert "item-shelved" not in cache.trash_ids
    assert bw.calls("GET", "/object/item/item-shelved") == 1
    assert fingerprint_of(cache, tmp_path) == fingerprint_of(before, tmp_path)


def test_an_account_with_premium_gets_no_archived_item_by_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    write_cli_state(tmp_path, monkeypatch, [ARCHIVED_TRASHED, SHELVED])
    bw = fake(premium=True)
    bw.archived.append(dict(SHELVED))
    cache = loaded(bw)
    assert cache.archived == [SHELVED]
    assert cache.from_state == set()
    assert bw.calls("GET", "/object/item/item-shelved") == 0


def test_a_named_item_bw_serve_answers_as_not_archived_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The CLI state can lag behind bw serve: what a GET answers counts."""
    write_cli_state(tmp_path, monkeypatch, [SHELVED])
    bw = fake(premium=False)
    bw.trashed.append({**SHELVED, "archivedDate": None, "deletedDate": "2026-10-22T10:00:00.000Z"})
    cache = loaded(bw)
    assert cache.archived == []
    assert cache.from_state == set()


def test_an_unreadable_cli_state_leaves_the_listings_and_is_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    monkeypatch.setenv("BITWARDENCLI_APPDATA_DIR", str(tmp_path))
    bw = fake(premium=False)
    with caplog.at_level(logging.WARNING):
        cache = loaded(bw)
    assert cache.loaded
    assert cache.trash_ids == {"item-trashed"}
    assert "cannot read bw's CLI state" in caplog.text


NOTE = {
    "id": "tool",
    "type": 2,
    "name": "bwtidy",
    "organizationId": None,
    "revisionDate": "2026-10-26T14:00:00.000Z",
    "archivedDate": "2026-10-26T15:00:00.000Z",
}


def without_premium() -> FakeBwServe:
    bw = FakeBwServe([{"id": "login-1", "type": 1, "name": "Mail"}])
    bw.archived = [dict(NOTE)]
    bw.premium = False
    return bw


def reload(bw: FakeBwServe, between: object = None) -> VaultCache:
    """A cache that keeps the note unlisted, loaded again once bw serve answers what the
    test set up."""

    async def go() -> VaultCache:
        client = BwClient(bw.http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        cache.keep_unlisted(await client.get_item("tool"))
        if callable(between):
            between()
        await cache.load()
        return cache

    return asyncio.run(go())


def test_a_load_gets_the_unlisted_note_again_by_id():
    bw = without_premium()

    def save() -> None:
        bw.archived[0]["revisionDate"] = "2026-10-26T16:00:00.000Z"

    cache = reload(bw, save)
    assert cache.unlisted == {"tool"}
    assert [(i["id"], i["revisionDate"]) for i in cache.archived] == [
        ("tool", "2026-10-26T16:00:00.000Z")
    ]


def test_a_failed_get_keeps_the_unlisted_note_and_its_copy():
    """A 500 from bw serve says nothing of the note, so the load keeps the id and the copy
    it held, and the next load gets the note again."""
    bw = without_premium()

    def broken() -> None:
        bw.fail_at.add(("GET", "/object/item/tool"))
        bw.fail_status = 500

    cache = reload(bw, broken)
    assert cache.unlisted == {"tool"}
    assert [i["id"] for i in cache.archived] == ["tool"]
    assert cache.archived[0]["revisionDate"] == NOTE["revisionDate"]


def test_bw_serves_not_found_drops_the_unlisted_note():
    bw = without_premium()

    def gone() -> None:
        bw.archived = []

    cache = reload(bw, gone)
    assert cache.unlisted == set()
    assert cache.archived == []


def replaced(answer: dict) -> VaultCache:
    """A cache that keeps the unlisted note, after replace_item put this answer of a PUT of it
    in place."""

    async def go() -> VaultCache:
        client = BwClient(without_premium().http())
        await client.unlock(PASSWORD)
        cache = VaultCache(client, on_load=nothing)
        await cache.load()
        cache.keep_unlisted(await client.get_item("tool"))
        cache.replace_item(answer["id"], answer)
        return cache

    return asyncio.run(go())


def test_an_answer_without_an_archived_date_moves_the_note_to_the_active_items():
    """Without premium bw takes the archived note a PUT edits out of the archive, so the
    cache holds it among the active items and no longer gets it by id."""
    answer = {k: v for k, v in NOTE.items() if k != "archivedDate"}
    cache = replaced(answer)
    assert [i["id"] for i in cache.items] == ["login-1", "tool"]
    assert cache.items[-1] is answer
    assert cache.archived == []
    assert cache.unlisted == set()


def test_an_answer_with_an_archived_date_stays_among_the_archived_items():
    answer = {**NOTE, "revisionDate": "2026-10-26T16:00:00.000Z"}
    cache = replaced(answer)
    assert [i["id"] for i in cache.items] == ["login-1"]
    assert cache.archived == [answer]
    assert cache.unlisted == {"tool"}


def test_an_answer_for_an_item_the_cache_lacks_changes_nothing():
    cache = replaced({"id": "other", "type": 2, "name": "Other"})
    assert [i["id"] for i in cache.items] == ["login-1"]
    assert [i["id"] for i in cache.archived] == ["tool"]
