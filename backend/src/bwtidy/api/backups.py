"""Backup routes: list the encrypted backups, take one by hand, download or delete one, and
re-encrypt the old ones with an earlier master password or continue without it."""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from bwtidy.api.app_state import app_state
from bwtidy.api.deps import RequestHeader, Session, require_request_header, too_many_tries
from bwtidy.backups import BackupInfo, BackupInUse, list_backups
from bwtidy.protocol import SESSION_COOKIE
from bwtidy.session import SessionEnded, TooManyTries, WrongPassword

router = APIRouter(prefix="/api/backups")


## the answer to an earlier master password that opened no old backup and no kept identity
OPENS_NOTHING = (
    "This password opens none of the old backups. They may need an even earlier master password."
)


class Backup(BaseModel):
    name: str
    size: int
    time: datetime
    ## it does not open with the master password of the session (docs/explanation/login.md, The
    ## backups after a master password change)
    old: bool = False

    @classmethod
    def of(cls, info: BackupInfo, old: bool = False) -> "Backup":
        return cls(name=info.name, size=info.size, time=info.time, old=old)


class EarlierPassword(BaseModel):
    password: str


class EarlierPasswordAnswer(BaseModel):
    ## how many old backups it re-encrypted with the master password
    reencrypted: int
    ## how many old backups are left
    left: int


def backup_dir_of(request: Request) -> Path:
    return app_state(request).settings.backup_dir


@router.get("")
async def list_all(request: Request, session: Session) -> list[Backup]:
    old = {b.name for b in app_state(request).backups.generations.old()}
    return [Backup.of(b, b.name in old) for b in list_backups(backup_dir_of(request))]


@router.post("/earlier-password")
async def earlier_password(
    request: Request,
    session: Session,
    body: EarlierPassword,
    x_bwtidy_request: RequestHeader = None,
) -> EarlierPasswordAnswer:
    """Try an earlier master password on the old backups, the most recent first, and on the
    identities for hidden values kept aside. Re-encrypts each backup it opens with the master
    password. 422 when it opens nothing, counted like a wrong login password, 429 while the
    next try has to wait."""
    require_request_header(x_bwtidy_request)
    state = app_state(request)
    answer = EarlierPasswordAnswer(reencrypted=0, left=0)

    async def attempt(stopped: Callable[[], bool]) -> bool:
        if stopped():
            raise SessionEnded
        result = await state.backups.reencrypt_old(body.password, stopped)
        if stopped():
            raise SessionEnded
        identity = session.hidden is not None and await session.hidden.recover(body.password)
        answer.reencrypted, answer.left = result.reencrypted, result.left
        return result.reencrypted > 0 or identity

    try:
        await session.check_earlier_password(request.cookies.get(SESSION_COOKIE), attempt)
    except SessionEnded:
        raise HTTPException(status_code=401, detail="Not logged in") from None
    except TooManyTries as error:
        raise too_many_tries(error) from None
    except WrongPassword:
        raise HTTPException(status_code=422, detail=OPENS_NOTHING) from None
    return answer


@router.post("/earlier-password/skip", status_code=204)
async def skip_earlier_password(
    request: Request, session: Session, x_bwtidy_request: RequestHeader = None
) -> Response:
    """Continue without it: the previous master password is no longer asked for at a login.
    Every backup stays as it is."""
    require_request_header(x_bwtidy_request)
    app_state(request).backups.generations.skip()
    return Response(status_code=204)


@router.post("", status_code=201)
async def create(request: Request, session: Session) -> Backup:
    ## through the keeper, so it never runs beside a background backup
    return Backup.of(await app_state(request).backups.take_backup())


@router.get("/{name}")
async def download(request: Request, session: Session, name: str) -> FileResponse:
    """The encrypted file as a download. Only a name the listing knows, so no path works."""
    directory = backup_dir_of(request)
    if name not in {b.name for b in list_backups(directory)}:
        raise HTTPException(status_code=404, detail="No such backup")
    return FileResponse(directory / name, media_type="application/octet-stream", filename=name)


@router.delete("/{name}", status_code=204)
async def delete(request: Request, session: Session, name: str) -> None:
    """Delete one backup and its fingerprint. 409 for the newest backup (the next write may
    reuse it), for the one a running write selected and for one a queue entry still needs,
    404 for a name the directory lacks."""
    try:
        await app_state(request).backups.delete_backup(name)
    except KeyError:
        raise HTTPException(status_code=404, detail="No such backup") from None
    except BackupInUse as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
