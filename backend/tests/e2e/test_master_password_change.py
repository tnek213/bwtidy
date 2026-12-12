"""After a master password change bwtidy asks for the previous one, the yellow Restore of an
old backup takes an earlier master password (docs/explanation/login.md) and so does the
Queue for a secret value queued before the change (docs/reference/ui.md, Queue).

The test changes the dev account's master password in Vaultwarden for real and changes it back
at the end, whatever happens. It uses Example Mail recovery codes, which no other test touches.
"""

import contextlib
import os
import re
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from devlib.stacks import env_file, read_env, stack_number, tls_dir
from playwright.sync_api import Page, expect
from support.api import Api, commit_new_entries, last_entry_id, rows_by_name, secret_is
from support.login import (
    EMAIL,
    PASSWORD,
    enter_account,
    log_in,
    log_out,
    log_out_of_bitwarden,
    unlock,
    web_login,
    web_login_done,
)
from support.pages import UNLOCK_TIMEOUT, grid, item_cell, search
from support.queue_page import open_queue

from bwtidy.protocol import REQUEST_HEADER
from tests.support.master_password import ChangeFailed, change_master_password

## dev only, the master password the test changes to and back from
CHANGED = "bwtidy-dev-password-3"
NAME = "Example Mail recovery codes"
EDITED = "Notes changed by the master password e2e test"
ROOT = Path(__file__).resolve().parents[3]
PROMPT = "Your master password changed"
NEEDS_EARLIER = "This backup needs an earlier master password"


def change(old: str, new: str) -> None:
    """Change the master password through the stack's Vaultwarden, as the host reaches it."""
    stack = stack_number(os.environ)
    port = read_env(env_file(ROOT, stack))["BWTIDY_VW_PORT"]
    change_master_password(
        EMAIL,
        old,
        new,
        server=f"https://localhost:{port}",
        ca_file=str(tls_dir(ROOT, stack) / "cert.pem"),
    )


## the second CLI states other e2e tests use in the app container. The change of the master
## password ends their logins, so they log in again when they are gone
OTHER_DEVICES = "rm -rf /tmp/bwtidy-e2e /tmp/bwcheck-e2e"
## Vaultwarden out of the app container's reach, so a commit fails at its sync and its entries
## stay pending, and back again
HOSTS_COPY = "/tmp/hosts-e2e"
CUT_OFF_SERVER = f"cp /etc/hosts {HOSTS_COPY} && echo '127.0.0.1 vaultwarden' >> /etc/hosts"
## the auto-commit of TEST_AUTO_COMMIT runs after 10 s, then its sync waits for an answer
COMMIT_FAILS_TIMEOUT = 120
REACH_SERVER = f"if [ -f {HOSTS_COPY} ]; then cat {HOSTS_COPY} > /etc/hosts && rm {HOSTS_COPY}; fi"
DEV_VAULT = ROOT / "scripts" / "dev-vault"
CLEANUP_TIMEOUT = 120
## the right earlier password re-encrypts every old backup, two scrypt passes each, and late in
## the suite the stack holds dozens of backups
REENCRYPT_TIMEOUT = 600_000


def as_root(script: str) -> None:
    subprocess.run(
        [str(DEV_VAULT), "exec", "--root", "sh", "-c", script],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=CLEANUP_TIMEOUT,
        check=True,
    )


@pytest.fixture
def changed_back(page: Page) -> Iterator[None]:
    """Change the master password back at the end and leave the stack as the other tests
    expect it: every backup and the identity for hidden values under the dev master password,
    no prompt, the other devices' CLI states gone and the account's CLI logged out."""
    try:
        yield
    finally:
        as_root(REACH_SERVER)
        page.request.post("/api/bw-logout", headers={REQUEST_HEADER: "1"})
        with contextlib.suppress(ChangeFailed):
            change(CHANGED, PASSWORD)
        subprocess.run(
            [str(DEV_VAULT), "exec", "sh", "-c", OTHER_DEVICES],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=CLEANUP_TIMEOUT,
        )
        enter_account(page)
        log_in(page)
        grid(page)
        ## a 422 when the test stopped before the change, there is nothing to move back then
        page.request.post(
            "/api/backups/earlier-password",
            data={"password": CHANGED},
            headers={REQUEST_HEADER: "1"},
            timeout=REENCRYPT_TIMEOUT,
        )
        page.request.post("/api/backups/earlier-password/skip", headers={REQUEST_HEADER: "1"})
        page.request.post("/api/bw-logout", headers={REQUEST_HEADER: "1"})


def change_log_row(page: Page):
    page.get_by_role("button", name="Change log", exact=True).click()
    log = page.get_by_role("table", name="Change log")
    rows = log.get_by_role("row").filter(has=page.get_by_role("cell", name=NAME, exact=True))
    return rows.filter(has=page.get_by_text("setLeaf", exact=True)).first


@pytest.mark.usefixtures("changed_back")
def test_a_changed_master_password_asks_for_the_previous_one(unlocked_page: Page, api: Api):
    page = unlocked_page
    before = rows_by_name(api)[NAME]
    old_notes = before["cells"].get("notes")
    search(page, NAME)
    after = last_entry_id(api)
    item_cell(page, before["id"], "notes").dblclick()
    page.locator(".ag-popup-editor textarea").fill(EDITED)
    page.get_by_text(re.compile(r"^\d+ of \d+ items$")).click()
    commit_new_entries(api, after)

    log_out_of_bitwarden(page)
    change(PASSWORD, CHANGED)
    web_login(page, CHANGED)
    assert web_login_done(page)
    prompt = page.get_by_role("region", name=PROMPT)
    expect(prompt).to_be_visible()
    expect(prompt).to_contain_text("still need your previous master password")
    prompt.get_by_role("button", name="Later", exact=True).click()
    expect(prompt).to_have_count(0)

    ## Later only hides it until the next login
    log_out(page)
    unlock(page, CHANGED)
    grid(page)
    expect(prompt).to_be_visible(timeout=UNLOCK_TIMEOUT)
    prompt.get_by_role("button", name="Continue without it", exact=True).click()
    confirm = page.get_by_role("dialog", name="Continue without the previous master password?")
    expect(confirm).to_contain_text("The old backups stay where they are")
    expect(confirm.get_by_role("link", name="restore guide")).to_be_visible()
    confirm.get_by_role("button", name="Continue without it", exact=True).click()
    expect(confirm).to_have_count(0)
    expect(prompt).to_have_count(0)

    entry = change_log_row(page)
    restore = entry.get_by_role("button", name="Restore", exact=True)
    expect(restore).to_have_attribute("title", NEEDS_EARLIER)
    expect(restore).to_have_class(re.compile("MuiButton-colorWarning"))
    restore.click()
    dialog = page.get_by_role("dialog", name="Earlier master password")
    expect(dialog).to_contain_text("it stays where it is")
    expect(dialog.get_by_role("link", name="restore guide")).to_have_attribute(
        "href", "/docs/restore/"
    )
    field = dialog.get_by_label("Earlier master password")
    field.fill("not an earlier master password")
    dialog.get_by_role("button", name="Re-encrypt", exact=True).click()
    expect(dialog.get_by_role("alert")).to_contain_text("opens none of the old backups")
    field.fill(PASSWORD)
    dialog.get_by_role("button", name="Re-encrypt", exact=True).click()

    restoring = page.get_by_role("dialog", name="Restore")
    expect(restoring).to_contain_text("Re-encrypted", timeout=REENCRYPT_TIMEOUT)
    expect(restoring).to_contain_text("No old backups are left")
    plan = restoring.get_by_role("list", name="What the restore does")
    expect(plan.get_by_role("listitem")).to_contain_text(NAME)
    after = last_entry_id(api)
    restoring.get_by_role("button", name="Restore").click()
    expect(restoring).to_be_hidden()
    commit_new_entries(api, after)
    restored = rows_by_name(api)[NAME]["cells"].get("notes") == old_notes
    assert restored, "the notes are not the old ones after the restore"
    ## the log shows the restore, so the row now holds a Restored button beside Restore
    expect(entry.get_by_role("button", name=re.compile(r"^Restored "))).to_be_visible()
    expect(entry.get_by_role("button", name="Restore", exact=True)).not_to_have_class(
        re.compile("MuiButton-colorWarning")
    )


PIN_COLUMN = "fields.Recovery PIN"
FIRST_PIN = "e2e-first-pin-4417"
QUEUED_PIN = "e2e-queued-pin-5150"


def queue_ui(api: Api, operation: dict) -> int:
    """Queue an operation as the grid does, answer the entry's id."""
    return api.post("/api/queue", {"operations": [operation]})["ids"][0]


def set_pin(api: Api, value: str) -> dict:
    row = rows_by_name(api)[NAME]
    return {
        "kind": "setLeaf",
        "itemId": row["id"],
        "revisionDate": row["revisionDate"],
        "column": PIN_COLUMN,
        "value": value,
        "fieldType": 1,
    }


@pytest.mark.usefixtures("changed_back")
def test_the_queue_opens_a_value_queued_before_the_change_without_a_restore(
    unlocked_page: Page, api: Api
):
    """A secret value queued under the previous master password stays pending through the
    change, as the session end cannot reach the server. After the change the Queue takes the
    earlier master password, also after Continue without it, and the entry is written."""
    page = unlocked_page
    ## a write with its backup, which is old after the change, so the login asks
    after = last_entry_id(api)
    queue_ui(api, set_pin(api, FIRST_PIN))
    commit_new_entries(api, after)
    as_root(CUT_OFF_SERVER)
    entry_id = queue_ui(api, set_pin(api, QUEUED_PIN))
    ## the auto-commit fails first, so no connection to the server is left for the session end
    deadline = time.monotonic() + COMMIT_FAILS_TIMEOUT
    while not api.get("/api/queue/auto-commit")["error"]:
        assert time.monotonic() < deadline, "the auto-commit reached the server"
        time.sleep(1)
    log_out_of_bitwarden(page)
    as_root(REACH_SERVER)
    change(PASSWORD, CHANGED)

    web_login(page, CHANGED)
    assert web_login_done(page)
    prompt = page.get_by_role("region", name=PROMPT)
    expect(prompt).to_be_visible()
    prompt.get_by_role("button", name="Continue without it", exact=True).click()
    confirm = page.get_by_role("dialog", name="Continue without the previous master password?")
    confirm.get_by_role("button", name="Continue without it", exact=True).click()
    expect(prompt).to_have_count(0)

    open_queue(page)
    box = page.get_by_role("alert").filter(has_text="queued before your master password changed")
    expect(box).to_be_visible(timeout=UNLOCK_TIMEOUT)
    page.get_by_role("tab", name=re.compile("^Failed")).click()
    failed = page.get_by_test_id(f"queue-entry-{entry_id}")
    expect(failed).to_contain_text("on the Queue page")
    expect(failed).not_to_contain_text(QUEUED_PIN)

    box.get_by_role("button", name="Earlier master password").click()
    dialog = page.get_by_role("dialog", name="Earlier master password")
    field = dialog.get_by_label("Earlier master password")
    expect(field).to_have_attribute("data-bwignore", "true")
    expect(field).to_have_attribute("autocomplete", "off")
    field.fill("not an earlier master password")
    dialog.get_by_role("button", name="Open", exact=True).click()
    expect(dialog.get_by_role("alert")).to_contain_text("opens none of the old backups")
    field.fill(PASSWORD)
    dialog.get_by_role("button", name="Open", exact=True).click()
    opened = page.get_by_role("alert").filter(has_text="can be written now")
    expect(opened).to_be_visible(timeout=REENCRYPT_TIMEOUT)
    expect(dialog).to_have_count(0)
    expect(box).to_have_count(0)
    expect(page.get_by_text(PASSWORD, exact=False)).to_have_count(0)

    failed.get_by_role("button", name="Retry", exact=True).click()
    page.get_by_role("tab", name=re.compile("^Applied")).click()
    expect(page.get_by_test_id(f"queue-entry-{entry_id}")).to_be_visible(timeout=UNLOCK_TIMEOUT)
    assert secret_is(api, rows_by_name(api)[NAME], PIN_COLUMN, QUEUED_PIN)
    ## the prompt stays away for this change after Continue without it
    page.reload()
    grid(page)
    expect(prompt).to_have_count(0)

    row = rows_by_name(api)[NAME]
    after = last_entry_id(api)
    queue_ui(
        api,
        {
            "kind": "removeLeaf",
            "itemId": row["id"],
            "revisionDate": row["revisionDate"],
            "column": PIN_COLUMN,
        },
    )
    commit_new_entries(api, after)
