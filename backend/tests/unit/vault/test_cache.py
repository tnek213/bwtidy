"""The unlisted archived items of VaultCache: every load gets them again by id."""

import asyncio

from bwtidy.bw.client import BwClient
from bwtidy.vault.cache import VaultCache
from tests.support.fake_bw import PASSWORD, FakeBwServe
from tests.support.hooks import nothing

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
