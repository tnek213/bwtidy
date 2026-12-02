"""VaultCache.load (vault/cache.py): the items in the trash and the archived ones, also of an
account without premium, whose listings leave out every archived item."""

import asyncio
import logging
from pathlib import Path

import pytest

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
