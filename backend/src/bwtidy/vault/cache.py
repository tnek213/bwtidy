"""The unlocked vault, held in RAM while a session lasts."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from bwtidy.bw import (
    BwClient,
    BwError,
    BwNotFound,
    BwUnavailable,
    CliArchived,
    CliStateError,
    cli_archived_ids,
)
from bwtidy.items.coordinates import Lookups
from bwtidy.vault.own_writes import OwnWrites

log = logging.getLogger(__name__)

## how long a listing waits for bw serve to decrypt the items again after a sync
## (see list_items_settled), read at call time so tests can monkeypatch them
EMPTY_LIST_RETRIES = 25
EMPTY_LIST_DELAY = 0.2

Objects = list[dict[str, Any]]
Listing = Callable[[], Awaitable[Objects]]


async def list_until(listing: Listing, settled: Callable[[Objects], bool]) -> Objects:
    """Call the listing again, with the retry budget, until settled(result) holds.

    The first answer is returned at once when it is settled, so nothing waits in the
    normal case. Once the budget is spent the last answer is returned, settled or not.
    """
    result = await listing()
    for _ in range(EMPTY_LIST_RETRIES):
        if settled(result):
            break
        await asyncio.sleep(EMPTY_LIST_DELAY)
        result = await listing()
    return result


async def list_items_settled(client: BwClient) -> list[dict[str, Any]]:
    """GET /list/object/items, asked again while it answers an empty list.

    Right after a POST /sync that fetched something, bw serve 2026.10.0 answers an empty
    item list for a moment while it decrypts the ciphers again. Taking that at face value
    would make the write path call every item vanished, a login create a second tool note
    and a backup hold no items. A vault is only ever empty before the first login created
    the tool note, so an empty list is retried for a few seconds before it is believed.
    """
    return await list_until(client.list_items, bool)


def _archived_outside_trash(item: dict[str, Any], item_id: str) -> bool:
    return (
        item.get("id") == item_id and bool(item.get("archivedDate")) and not item.get("deletedDate")
    )


class VaultCache:
    """The vault in RAM: its items, folders, collections, organizations, the items in the
    trash and the archived items, and own, the chain of bwtidy's own writes this session
    (own_writes.py)."""

    def __init__(self, client: BwClient, on_load: Callable[[], None]) -> None:
        self._client = client
        ## runs after every load, its failure is only logged
        self._on_load = on_load
        self.items: list[dict[str, Any]] = []
        self.folders: list[dict[str, Any]] = []
        self.collections: list[dict[str, Any]] = []
        self.organizations: list[dict[str, Any]] = []
        ## the items in the trash, so a folder that still holds one is not deleted, and the ids
        ## of every item in the trash (the archived ones too, also without premium, see
        ## _archived_trash), so a restore knows what it can take out of it
        self.trashed: list[dict[str, Any]] = []
        self.trash_ids: set[str] = set()
        ## the archived items, which every other listing leaves out: those that are not in the
        ## trash (archived) and those that are (archived_trash). The backups' fingerprint, the
        ## restores and the folder checks read them (docs/spec.md, Backups)
        self.archived: list[dict[str, Any]] = []
        self.archived_trash: list[dict[str, Any]] = []
        ## the ids of the archived items bw serve does not list but answers by id (the tool note
        ## of an account without premium, see keep_unlisted). Every load gets them again.
        self.unlisted: set[str] = set()
        ## the ids of the archived items that only bw's CLI state names (an account without
        ## premium), in the trash or not, fetched by id on every load. The fingerprint leaves
        ## them out like a backup does (listed_archived), and a restore refuses them
        ## (restore_plan.plan_restore)
        self.from_state: set[str] = set()
        self.loaded = False
        self.own = OwnWrites()
        ## how many loads replaced the items, so what is computed from them (formats.py) knows
        ## when it was computed from items that are gone
        self.loads = 0

    def lookups(self) -> Lookups:
        """Names for the ids the items refer to, as the cache holds them now."""
        return Lookups.build(self.folders, self.organizations, self.collections)

    def items_by_id(self) -> dict[str, dict[str, Any]]:
        """The items by id, an item without an id left out."""
        return {item["id"]: item for item in self.items if item.get("id")}

    def archived_by_id(self) -> dict[str, dict[str, Any]]:
        """The archived items that are not in the trash by id, an item without an id left out."""
        return {item["id"]: item for item in self.archived if item.get("id")}

    def listed_archived(self) -> list[dict[str, Any]]:
        """The archived items outside the trash that a backup's fingerprint counts: the
        listing's and the unlisted ones, not those only bw's CLI state names (docs/spec.md,
        Backups)."""
        return [i for i in self.archived if i.get("id") not in self.from_state]

    def set_aside(self) -> list[dict[str, Any]]:
        """The items the item listing leaves out: those in the trash and the archived ones."""
        return [*self.trashed, *self.archived, *self.archived_trash]

    def keep_unlisted(self, item: dict[str, Any]) -> None:
        """Hold an archived item the archived listing lacks, now and after every load."""
        item_id = item.get("id")
        if not item_id:
            return
        self.unlisted.add(item_id)
        self.from_state.discard(item_id)
        self.archived = [*(i for i in self.archived if i.get("id") != item_id), item]

    async def _unlisted_again(self, before: dict[str, dict[str, Any]]) -> None:
        """Get every unlisted archived item again by id, as no listing brings it.

        An item a listing holds now, one bw serve does not know, or one that is no archived
        item outside the trash any more is dropped from the unlisted ones. Any other error of
        bw serve keeps the id and the copy of before, the item held before this load.
        """
        listed = {i.get("id") for i in [*self.items, *self.archived, *self.archived_trash]}
        for item_id in sorted(self.unlisted):
            if item_id in listed:
                self.unlisted.discard(item_id)
                continue
            try:
                item = await self._client.get_item(item_id)
            except BwNotFound:
                self.unlisted.discard(item_id)
                continue
            except BwUnavailable:
                raise
            except BwError as error:
                log.warning("Could not get the unlisted archived item %s: %s", item_id, error)
                if item_id in before:
                    self.archived.append(before[item_id])
                continue
            if _archived_outside_trash(item, item_id):
                self.archived.append(item)
            else:
                self.unlisted.discard(item_id)

    def replace_item(self, item_id: str, item: dict[str, Any]) -> None:
        """Put bw serve's answer to an own PUT in place of the active or archived item until
        the next load. An answer of another id, or for an item the cache holds in neither,
        changes nothing.

        The answer goes among the archived items when it has an archivedDate and among the
        active ones when it has none: without premium bw takes an archived item it edits out
        of the archive (docs/spec.md, The tool note).
        """
        if item.get("id") != item_id:
            return
        archived = bool(item.get("archivedDate"))
        stays, leaves = (self.archived, self.items) if archived else (self.items, self.archived)
        if any(i.get("id") == item_id for i in stays):
            stays = [item if i.get("id") == item_id else i for i in stays]
        elif any(i.get("id") == item_id for i in leaves):
            leaves = [i for i in leaves if i.get("id") != item_id]
            stays = [*stays, item]
        if archived:
            self.archived, self.items = stays, leaves
        else:
            self.items, self.archived = stays, leaves
            self.unlisted.discard(item_id)
            self.from_state.discard(item_id)

    async def load(self) -> None:
        self.items = await list_items_settled(self._client)
        self.loads += 1
        self.folders = await self._client.list_folders()
        self.collections = await self._client.list_collections()
        self.organizations = await self._client.list_organizations()
        self.trashed = await self._client.list_trash()
        before = {i["id"]: i for i in self.archived if i.get("id") in self.unlisted}
        self.archived = await self._client.list_archived()
        state = self._cli_state()
        self.from_state = set()
        self.archived_trash = await self._archived_trash(state)
        await self._unlisted_again(before)
        await self._archived_from_state(state)
        self.trash_ids = {i["id"] for i in [*self.trashed, *self.archived_trash] if i.get("id")}
        self.loaded = True
        try:
            self._on_load()
        except Exception as error:
            ## the type only: a message could carry a value the listener touched
            log.warning("After loading the vault: %s", type(error).__name__)

    @staticmethod
    def _cli_state() -> CliArchived | None:
        """The archived items bw's CLI state names, None (logged) when it cannot be read."""
        try:
            return cli_archived_ids()
        except CliStateError as error:
            log.warning("The archived items may be incomplete: %s", error)
            return None

    async def _archived_trash(self, state: CliArchived | None) -> Objects:
        """The archived items in the trash: the listing's, and those bw's CLI state names
        besides, fetched by id.

        Without premium bw lists no archived item, so the listing is empty and only the CLI
        state names them (docs/spec.md, Backups). With premium the listing has them all and
        nothing is fetched. A CLI state that cannot be read leaves the listing.
        """
        listed = await self._client.list_archived(trash=True)
        if state is None:
            return listed
        known = {i["id"] for i in [*self.trashed, *listed] if i.get("id")}
        for item in await self._get_named(state.trash - known, "in the trash"):
            if item.get("archivedDate") and item.get("deletedDate"):
                listed.append(item)
                self.from_state.add(item["id"])
        return listed

    async def _archived_from_state(self, state: CliArchived | None) -> None:
        """Add the archived items outside the trash that bw's CLI state names and no listing
        has, fetched by id, to the archived items, their ids to from_state.

        Without premium bw lists no archived item, and a restore would take such an item for
        gone (docs/spec.md, Restoring a change log row). With premium the listing has them
        all and nothing is fetched.
        """
        if state is None:
            return
        known = {i.get("id") for i in [*self.items, *self.archived, *self.archived_trash]}
        for item in await self._get_named(state.outside - known, "outside the trash"):
            if _archived_outside_trash(item, item["id"]):
                self.archived.append(item)
                self.from_state.add(item["id"])

    async def _get_named(self, item_ids: set[str], where: str) -> Objects:
        """The items of these ids as bw serve answers them, one it cannot read left out and
        logged."""
        found = []
        for item_id in sorted(item_ids):
            try:
                item = await self._client.get_item(item_id)
            except BwUnavailable:
                raise
            except BwError as error:
                log.warning(
                    "Archived item %s %s cannot be read: %s",
                    item_id,
                    where,
                    type(error).__name__,
                )
                continue
            if item.get("id") == item_id:
                found.append(item)
        return found

    def clear(self) -> None:
        self.items = []
        self.folders = []
        self.collections = []
        self.organizations = []
        self.trashed = []
        self.trash_ids = set()
        self.archived = []
        self.archived_trash = []
        self.unlisted = set()
        self.from_state = set()
        self.loaded = False
        self.own.clear()
