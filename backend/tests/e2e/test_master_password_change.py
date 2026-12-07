"""After a master password change bwtidy asks for the previous one, and the yellow Restore of an
old backup takes an earlier master password (docs/spec.md, The backup passwords).

The test changes the dev account's master password in Vaultwarden for real and changes it back
at the end, whatever happens. It uses Example Mail recovery codes, which no other test touches.
"""

import contextlib
import os
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from devlib.stacks import env_file, read_env, stack_number, tls_dir
from playwright.sync_api import Page, expect
from support.api import Api, commit_new_entries, last_entry_id, rows_by_name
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
DEV_VAULT = ROOT / "scripts" / "dev-vault"
CLEANUP_TIMEOUT = 120
## the right earlier password re-encrypts every old backup, two scrypt passes each, and late in
## the suite the stack holds dozens of backups
REENCRYPT_TIMEOUT = 600_000


@pytest.fixture
def changed_back(page: Page) -> Iterator[None]:
    """Change the master password back at the end and leave the stack as the other tests
    expect it: every backup and the identity for hidden values under the dev master password,
    no prompt, the other devices' CLI states gone and the account's CLI logged out."""
    try:
        yield
    finally:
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
    restore = entry.get_by_role("button", name="Restore")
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
    expect(entry.get_by_role("button", name="Restore")).not_to_have_class(
        re.compile("MuiButton-colorWarning")
    )
