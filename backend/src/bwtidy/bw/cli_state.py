"""What bwtidy reads of bw's CLI state file: the ids of the archived items in the trash."""

import json
import os
from pathlib import Path

## bw's CLI keeps every cipher in <appdata>/data.json, encrypted, under a key ending _ciphers
CLI_STATE = "data.json"
CLI_CIPHERS_SUFFIX = "_ciphers"
CLI_APPDATA = "BITWARDENCLI_APPDATA_DIR"


class CliStateError(Exception):
    """bw's CLI state cannot be read or is not what bw writes."""


def cli_archived_trash_ids() -> set[str]:
    """The ids of the archived items in the trash in bw's CLI state, nothing else read.

    bw offers no listing of an archived item in the trash of an account without premium
    (matchesStateOptions keeps only items with `archived === c.isArchived`, and `archived` is
    forced false without premium), and `bw export` leaves out the trash. But bw's CLI syncs
    every cipher, trash and archive included, into its state file by id. Only `id`,
    `deletedDate` and `archivedDate` are read. Those are not secrets, the cipher stays
    encrypted in the file. Raises CliStateError when the file cannot be read.
    """
    appdata = os.environ.get(CLI_APPDATA)
    ## without appdata bw itself keeps no CLI state, and an account with premium lists
    ## its archived items in the trash, which the listings already have
    if not appdata:
        return set()
    try:
        state = json.loads((Path(appdata) / CLI_STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CliStateError(f"cannot read bw's CLI state: {error}") from None
    if not isinstance(state, dict):
        raise CliStateError("bw's CLI state is not a JSON object")
    found: set[str] = set()
    for key, value in state.items():
        if not key.endswith(CLI_CIPHERS_SUFFIX) or not isinstance(value, dict):
            continue
        for cipher_id, cipher in value.items():
            if not isinstance(cipher, dict):
                continue
            if cipher.get("deletedDate") and cipher.get("archivedDate"):
                found.add(str(cipher.get("id") or cipher_id))
    return found
