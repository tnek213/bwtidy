"""Talking to the Bitwarden CLI: HTTP to bw serve, its processes and bw's JSON.

It knows nothing of bwtidy's vocabulary.
"""

from bwtidy.bw.cli_state import (
    CliArchived,
    CliStateError,
    cli_archived_ids,
    cli_archived_trash_ids,
)
from bwtidy.bw.client import BwClient, BwError, BwNotFound, BwUnavailable
from bwtidy.bw.login import (
    BwLogin,
    BwLoginState,
    LoginRefused,
    NoLogin,
    NotFinished,
    NotRunning,
    WrongAccount,
)
from bwtidy.bw.process import run_cli
from bwtidy.bw.revision import same_revision
from bwtidy.bw.serve import BwServeProcess
from bwtidy.bw.server_version import ServerVersion, read_server_version, refusal, warning

__all__ = [
    "BwClient",
    "BwError",
    "BwLogin",
    "BwLoginState",
    "BwNotFound",
    "BwServeProcess",
    "BwUnavailable",
    "CliArchived",
    "CliStateError",
    "LoginRefused",
    "NoLogin",
    "NotFinished",
    "NotRunning",
    "ServerVersion",
    "WrongAccount",
    "cli_archived_ids",
    "cli_archived_trash_ids",
    "read_server_version",
    "refusal",
    "run_cli",
    "same_revision",
    "warning",
]
