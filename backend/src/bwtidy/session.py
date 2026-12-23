"""The one login session: unlocks bw serve, ends on timeout, logout or a new login.

The master password and the session key live only in this object, in RAM.
"""

import asyncio
import contextlib
import hmac
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bwtidy import passphrase
from bwtidy.backups import (
    BackupError,
    BackupGenerations,
    ReencryptResult,
    personal_export_items,
    reencrypt_all,
)
from bwtidy.bw import BwClient, BwError, BwUnavailable, ServerVersion, read_server_version
from bwtidy.config import HEARTBEAT_TIMEOUT, IDLE_TIMEOUT
from bwtidy.vault import (
    Formats,
    HiddenValues,
    ToolNoteError,
    ToolNoteId,
    Unlocked,
    VaultCache,
    backup_passwords,
    clear_plain_history,
    ensure_tool_note,
    has_plain_passwords,
    needs_history_clear,
    remove_plain_passwords,
    reprompt_on,
    turn_on_reprompt,
)

log = logging.getLogger(__name__)

CHECK_INTERVAL = 10.0
## how long a session's end waits for POST /lock: it goes on without its answer (the worker's
## exit stops bw serve), but the next login waits for that lock before it unlocks
LOCK_LIMIT = 10.0
## how much longer a login waits for a lock that gave no answer within LOCK_LIMIT before it
## gives up: bw serve still runs it and would lock the new unlock again
## (docs/architecture/backend.md)
LATE_LOCK_LIMIT = 20.0
## how long a session's end waits for the background backup's running step before it cancels
## the backup, which stops its bw
BACKUP_STOP_LIMIT = 30.0
## wrong passwords in a row against a running session before the waits start
FREE_TRIES = 3
FIRST_WAIT = 1.0
MAX_WAIT = 60.0


## the login's error when the archived tool note may exist but the export to find it failed
EXPORT_FAILED = (
    "bwtidy cannot find its note: Bitwarden lists no archived items for this account and the "
    "personal export failed ({reason}). bwtidy created no new note. Try to log in again"
)


class WrongPassword(Exception):
    """bw serve refused to unlock with the given master password."""


class SessionEnded(Exception):
    """The session that authorized an earlier password has expired or ended."""


class WorkerExits(Exception):
    """The worker is on its way out and starts no new session."""


class TooManyTries(Exception):
    """Too many wrong passwords against the running session, the next try waits."""

    def __init__(self, retry_after: float) -> None:
        super().__init__(f"Try again in {retry_after:.0f} s")
        self.retry_after = retry_after


@dataclass(frozen=True)
class SessionHooks:
    """What the layers above do at a session's start and end, passed by main.create_app."""

    ## once a session is unlocked and its cache loaded: the background backup, the login state,
    ## the worker's pending marker
    on_unlocked: Callable[[], None]
    ## while the vault is still unlocked, right before a session ends: the commit of the queued
    ## UI edits, whose failure is only logged
    before_end: Callable[[], Awaitable[None]]
    ## given BACKUP_STOP_LIMIT: stops a running background backup and drops the decrypted one
    on_ended: Callable[[float], Awaitable[None]]
    ## once a session ended and bw serve is locked, but not when a new login replaces the
    ## session: a worker exits there
    after_end: Callable[[], None]


@dataclass(frozen=True)
class _Verifier:
    """The running session's password as a salted scrypt hash, to check a new login against."""

    salt: bytes
    digest: bytes


class SessionManager:
    def __init__(
        self,
        client: BwClient,
        cache: VaultCache,
        tool_note_id: ToolNoteId,
        hooks: SessionHooks,
        backup_dir: Path | None = None,
        clock: Callable[[], float] = time.monotonic,
        hidden: HiddenValues | None = None,
        formats: Formats | None = None,
        generations: BackupGenerations | None = None,
        heartbeat_timeout: float = HEARTBEAT_TIMEOUT,
        idle_timeout: float = IDLE_TIMEOUT,
        bw_bin: str = "bw",
        read_server: Callable[[str | None], Awaitable[ServerVersion | None]] = read_server_version,
    ) -> None:
        self.client = client
        self._read_server = read_server
        self.bw_bin = bw_bin
        self.cache = cache
        self.tool_note_id = tool_note_id
        self.hooks = hooks
        self.backup_dir = backup_dir
        self.hidden = hidden
        self.generations = generations
        ## what was computed from the vault's values, which goes with the session like the cache
        self.formats = formats
        self._clock = clock
        self._heartbeat_timeout = heartbeat_timeout
        self._idle_timeout = idle_timeout
        self._lock = asyncio.Lock()
        self._token: str | None = None
        self._password: str | None = None
        self._session_key: str | None = None
        self._verifier: _Verifier | None = None
        ## one check at a time, so parallel guesses cannot pass the wait together
        self._check_lock = asyncio.Lock()
        self._wrong_tries = 0
        self._retry_at: float | None = None
        ## one earlier master password at a time (check_earlier_password)
        self._earlier_lock = asyncio.Lock()
        self._last_heartbeat = 0.0
        self._last_activity = 0.0
        self.mcp_enabled = False
        ## what the one-time migration of the note's plain passwords did to the backups, else None
        self.backup_reencryption: ReencryptResult | None = None
        ## the Vaultwarden release the server told at this session's unlock (bw/server_version.py)
        self.server: ServerVersion | None = None
        ## a worker: its first session that ends for good is its last, and it takes no new one
        ## from the moment that end starts
        self.one_session = False
        self.closed = False
        ## the last POST /lock, also once its wait ended: bw serve may still run it
        self._locking: asyncio.Task[bool] | None = None

    @property
    def password(self) -> str | None:
        return self._password

    @property
    def session_key(self) -> str | None:
        return self._session_key

    @property
    def active(self) -> bool:
        return self._token is not None

    @property
    def busy(self) -> bool:
        """A login, logout or timeout check runs right now (an unlock can take a while)."""
        return self._lock.locked()

    @property
    def unlocked(self) -> bool:
        """A session runs and has not timed out yet (the watcher ends it a little later)."""
        return self._token is not None and not self._expired(self._clock())

    async def login(self, password: str) -> str:
        """Unlock bw serve and start a new session, replacing a running one.

        While a session runs, the password must be that session's one (docs/explanation/login.md,
        The session): else WrongPassword, and the running session stays untouched. Raises
        WrongPassword when bw serve refuses the unlock, TooManyTries while the next check has to
        wait, WorkerExits on a worker on its way out, ToolNoteError when the tool note cannot be
        found or written, BwError when anything else fails.
        """
        log.info("Login: started")
        checked: _Verifier | None = None
        while True:
            verifier = self._verifier
            ## the slow hash runs outside the lock, so it holds up no timeout check or logout
            if verifier is not None and verifier is not checked:
                await self._check_password(password, verifier)
                checked = verifier
            async with self._lock:
                if self.closed:
                    log.info("Login: refused, the worker exits")
                    raise WorkerExits()
                ## another login replaced the session during the check
                if self._verifier is not None and self._verifier is not checked:
                    continue
                return await self._start(password)

    async def _check_password(self, password: str, verifier: _Verifier) -> None:
        async with self._check_lock:
            self._refuse_while_waiting("Login")
            digest = await asyncio.to_thread(passphrase.hash_password, password, verifier.salt)
            if hmac.compare_digest(digest, verifier.digest):
                self._wrong_tries = 0
                self._retry_at = None
                return
            self._count_wrong()
            log.info("Login: refused, not the running session's password")
            raise WrongPassword("not the running session's password")

    def _refuse_while_waiting(self, what: str) -> None:
        if self._retry_at is not None:
            wait = self._retry_at - self._clock()
            if wait > 0:
                log.info("%s: refused, too many wrong passwords", what)
                raise TooManyTries(wait)

    def _count_wrong(self) -> None:
        self._wrong_tries += 1
        if self._wrong_tries >= FREE_TRIES:
            doublings = min(self._wrong_tries - FREE_TRIES, 6)
            self._retry_at = self._clock() + min(FIRST_WAIT * 2**doublings, MAX_WAIT)

    async def check_earlier_password(
        self, token: str | None, attempt: Callable[[Callable[[], bool]], Awaitable[bool]]
    ) -> None:
        """Run one earlier password at a time with the login backoff.

        Ending the session or cancelling the request stops the attempt after its current file.
        It stays under the lock until the running step returns, even if the request is cancelled.
        """
        cancelled = False

        def stopped() -> bool:
            return cancelled or self.busy or not self.is_valid(token)

        async with self._earlier_lock:
            async with self._check_lock:
                if stopped():
                    raise SessionEnded
                self._refuse_while_waiting("Earlier master password")
            task = asyncio.ensure_future(attempt(stopped))
            try:
                opened = await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
                with contextlib.suppress(Exception):
                    await task
                raise
            async with self._check_lock:
                if stopped():
                    raise SessionEnded
                if opened:
                    self._wrong_tries = 0
                    self._retry_at = None
                    return
                self._count_wrong()
            log.info("Earlier master password: refused, it opened nothing")
            raise WrongPassword("the password opens none of the old backups")

    async def _start(self, password: str) -> str:
        ## locking first makes sure the unlock below really checks the password
        if self._token is not None:
            await self._end("a new login", replaced=True)
        else:
            await self._lock_bw_serve()
        await self._wait_for_late_lock()
        log.info("Login: bw serve locked")
        try:
            session_key = await self.client.unlock(password)
        except BwUnavailable:
            raise
        except BwError as error:
            raise WrongPassword(str(error)) from None
        log.info("Login: unlocked")
        salt = secrets.token_bytes(16)
        ## the hash runs in its thread while the steps below wait for bw serve
        hashing = asyncio.ensure_future(asyncio.to_thread(passphrase.hash_password, password, salt))
        reading: asyncio.Future[ServerVersion | None] | None = None
        try:
            await self.client.sync()
            log.info("Login: synced")
            await self.cache.load()
            log.info("Login: cache loaded")
            server_url = await self._check_unlocked()
            ## asked beside the steps below, it waits for the server alone
            reading = asyncio.ensure_future(self._read_server(server_url))
            note = await ensure_tool_note(
                self.client,
                self.cache,
                self.tool_note_id,
                lambda: self._personal_export(session_key),
            )
            log.info("Login: note ensured")
            if not reprompt_on(note):
                note = await turn_on_reprompt(self.client, self.cache, note["id"])
                log.info("Turned on master password re-prompt for the bwtidy note")
            reencryption = await self._check_backups(note, password)
            log.info("Login: backups checked")
            server = await self._server_version(reading)
            digest = await hashing
        except BaseException:
            hashing.cancel()
            if reading is not None:
                reading.cancel()
            await self._lock_bw_serve()
            self.cache.clear()
            if self.formats is not None:
                self.formats.clear()
            if self.hidden is not None:
                self.hidden.clear()
            if self.generations is not None:
                self.generations.end()
            raise
        now = self._clock()
        self._token = secrets.token_urlsafe(32)
        self._password = password
        self._session_key = session_key
        self._verifier = _Verifier(salt, digest)
        self._wrong_tries = 0
        self._retry_at = None
        self._last_heartbeat = now
        self._last_activity = now
        self.mcp_enabled = False
        self.backup_reencryption = reencryption
        self.server = server
        log.info("Vault unlocked, session started")
        ## the hooks are side effects of an unlock that already happened
        try:
            self.hooks.on_unlocked()
        except Exception as error:
            log.warning("Login: the on_unlocked hook failed (%s)", type(error).__name__)
        return self._token

    async def _personal_export(self, session_key: str | None) -> list[dict[str, Any]]:
        """The personal export's items for the tool note's lookup, a ToolNoteError when bw
        cannot export."""
        if session_key is None:
            raise ToolNoteError(EXPORT_FAILED.format(reason="bw serve gave no session key"))
        try:
            return await personal_export_items(self.bw_bin, session_key)
        except BackupError as error:
            log.warning("Login: the personal export for the bwtidy note failed: %s", error)
            raise ToolNoteError(EXPORT_FAILED.format(reason=error.detail)) from None

    async def _wait_for_late_lock(self) -> None:
        """Wait until a POST /lock that gave no answer within LOCK_LIMIT has ended.

        bw serve still runs such a lock (it waits for a CLI lock file that a bw left behind)
        and clears the vault's key when it ends, also after an unlock that
        came in the meantime. Raises BwUnavailable when it has not ended after LATE_LOCK_LIMIT,
        so nothing is unlocked while it can still land.
        """
        locking = self._locking
        if locking is None or locking.done():
            return
        log.info("Login: waiting for the lock of bw serve that gave no answer")
        loop = asyncio.get_running_loop()
        started = loop.time()
        done, _ = await asyncio.wait({locking}, timeout=LATE_LOCK_LIMIT)
        if not done:
            log.warning(
                "Login: refused, the lock of bw serve gave no answer within %.0f s more",
                LATE_LOCK_LIMIT,
            )
            raise BwUnavailable("bw serve has not finished locking the vault, try again")
        log.info("Login: the lock of bw serve ended, waited %.1f s more", loop.time() - started)

    @staticmethod
    async def _server_version(
        reading: asyncio.Future[ServerVersion | None],
    ) -> ServerVersion | None:
        """The server's release, None when asking it failed: that never fails the login."""
        try:
            return await reading
        except Exception as error:
            log.warning("Login: the server check failed (%s)", type(error).__name__)
            return None

    async def _check_unlocked(self) -> str | None:
        """Fail the login unless bw serve reports the vault unlocked once the cache is loaded.
        Answers the URL of the server bw is logged in to.

        A lock that lands during the login leaves bw serve locked behind an unlock that
        answered: the cache load then reads nothing it can decrypt.
        """
        status = await self.client.status()
        if status.get("status") != "unlocked":
            log.warning("Login: unlock check failed, bw serve does not report the vault unlocked")
            raise BwError("bw serve locked the vault again during the login, try again")
        log.info("Login: unlock checked")
        url = status.get("serverUrl")
        return url if isinstance(url, str) else None

    async def _check_backups(self, note: dict[str, Any], password: str) -> ReencryptResult | None:
        """Tell whether the master password changed since the last login, and what that makes
        of the backups (docs/explanation/login.md). Re-encrypts nothing.

        The stored identity for hidden values tells it in one scrypt pass: one that does not
        open with the master password is kept aside, the password changed, a new generation
        starts and the previous master password is asked for. A note that still holds an earlier
        version's plain passwords is migrated instead (_migrate).
        """
        if has_plain_passwords(note):
            return await self._migrate(note, password)
        if needs_history_clear(note):
            await self._clear_history(note["id"])
        identity = None if self.hidden is None else await self.hidden.unlock(password)
        await self._start_generation(password, identity)
        return None

    async def _start_generation(self, password: str, identity: Unlocked | None) -> None:
        if self.generations is not None:
            await asyncio.to_thread(
                self.generations.begin,
                password,
                identity is Unlocked.KEPT_ASIDE,
                identity is Unlocked.CREATED,
            )

    async def _migrate(self, note: dict[str, Any], password: str) -> ReencryptResult | None:
        """Use the plain passwords an earlier version kept in the note once, then remove them.

        The identity for hidden values and every backup that does not open with the master
        password are re-encrypted with it, the listed passwords tried newest first. A backup
        that opens with none of them is an old backup from then on. Only then does one PUT
        remove both fields, so a run cut off before it leaves the fields and the next login does
        it again. When the
        backups or the identity cannot be dealt with the fields stay too.
        """
        listed_passwords = backup_passwords(note)
        older = [listed for listed in listed_passwords if listed != password]
        if self.hidden is not None:
            unlocked = await self.hidden.unlock(password, older)
            if unlocked is Unlocked.UNAVAILABLE:
                await self._start_generation(password, None)
                return None
            for listed in older:
                await self.hidden.recover(listed)
        result: ReencryptResult | None = None
        if self.backup_dir is not None:
            try:
                result = await asyncio.to_thread(reencrypt_all, self.backup_dir, older, password)
            except BackupError as error:
                log.warning(
                    "Re-encrypting the backups stopped, the note keeps the fields: %s", error
                )
                await self._start_generation(password, None)
                return None
        if self.generations is not None and result is not None:
            await asyncio.to_thread(self.generations.begin_migrated, result.opened, result.failed)
        else:
            await self._start_generation(password, None)
        await remove_plain_passwords(self.client, self.cache, note["id"], listed_passwords)
        log.info("Removed the plain master passwords from the bwtidy note")
        await self._clear_history(note["id"])
        if result is None or (result.done == 0 and not result.failed):
            return None
        return result

    async def _clear_history(self, note_id: str) -> None:
        """Push the plain fields' values out of the note's password history, which the
        migration's PUT or a Bitwarden client put there. A run cut off midway goes on at the
        next login, which finds the entries or the throwaway field."""
        if await clear_plain_history(self.client, self.cache, note_id):
            log.info("Cleared the earlier master passwords from the bwtidy note's history")

    def is_valid(self, token: str | None) -> bool:
        if token is None or self._token is None:
            return False
        if not secrets.compare_digest(token.encode(), self._token.encode()):
            return False
        return not self._expired(self._clock())

    def heartbeat(self, token: str | None) -> bool:
        if not self.is_valid(token):
            return False
        self._last_heartbeat = self._clock()
        return True

    def touch(self, token: str | None) -> None:
        if self.is_valid(token):
            self._last_activity = self._clock()

    async def logout(self) -> None:
        async with self._lock:
            await self._end("logout")

    async def check_timeouts(self) -> None:
        async with self._lock:
            if self._token is not None and self._expired(self._clock()):
                await self._end("timeout")

    async def restore_after_restart(self) -> None:
        """Unlock a restarted bw serve again so a running session survives the restart."""
        async with self._lock:
            if self._password is None:
                return
            try:
                self._session_key = await self.client.unlock(self._password)
            except BwError:
                log.warning("Could not unlock the restarted bw serve, ending the session")
                await self._end("bw serve restarted")

    def _expired(self, now: float) -> bool:
        return (
            now - self._last_heartbeat >= self._heartbeat_timeout
            or now - self._last_activity >= self._idle_timeout
        )

    async def _end(self, reason: str, replaced: bool = False) -> None:
        """End the running session: the work before the end, then the wipe and the lock.

        Every step logs a line, so a session's end that stops
        somewhere shows where.
        """
        if self._token is None:
            return
        log.info("Session end: started, %s", reason)
        if self.one_session and not replaced:
            self.closed = True
        ## A login or a logout holds the session lock, so the attempt stops at its next step.
        async with self._earlier_lock:
            pass
        try:
            await self.hooks.before_end()
        except Exception:
            log.exception("The work before the session's end failed")
        await self.hooks.on_ended(BACKUP_STOP_LIMIT)
        self._token = None
        self._password = None
        self._session_key = None
        self._verifier = None
        self.mcp_enabled = False
        self.backup_reencryption = None
        self.server = None
        if self.generations is not None:
            self.generations.end()
        self.cache.clear()
        if self.formats is not None:
            self.formats.clear()
        if self.hidden is not None:
            self.hidden.clear()
        if await self._lock_bw_serve():
            log.info("Session end: bw serve locked")
        log.info("Session ended")
        if not replaced:
            self.hooks.after_end()

    async def _lock_bw_serve(self) -> bool:
        """Lock bw serve, waiting up to LOCK_LIMIT. Whether it answered that it locked.

        A lock without an answer by then keeps running (see _wait_for_late_lock), and while it
        runs it stands for the next lock too, so no second one queues up behind it.
        """
        if self._locking is None or self._locking.done():
            self._locking = asyncio.ensure_future(self._send_lock())
        try:
            async with asyncio.timeout(LOCK_LIMIT):
                return await asyncio.shield(self._locking)
        except TimeoutError:
            log.warning("Locking bw serve gave no answer within %.0f s, going on", LOCK_LIMIT)
            return False

    async def _send_lock(self) -> bool:
        try:
            await self.client.lock()
        except BwError as error:
            log.warning("Locking bw serve failed: %s", error)
            return False
        return True
