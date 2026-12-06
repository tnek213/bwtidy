"""Rename attachments in the cell menu of an attachments cell and its dialog (docs/spec.md, Grid,
the cell menu), one shot per step of docs/how-to/rename-attachment.md: the menu, the dialog, the
new name typed and the rename queued.

The auto-commit waits the product's 180 s while the test runs, so the rename stays queued for
its shot. The test then rejects it and sets the auto-commit back. The fixture vault_put_back puts
the item back when the rename was written all the same.
"""

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect
from support.api import Api
from support.pages import cell, settle

from tests.support.docs_shots import shot

pytestmark = pytest.mark.usefixtures("vault_put_back")

ITEM = "Internal CA"
OLD = "ca-notes.txt"
NEW = "ca-readme.txt"
DEFAULT_AUTO_COMMIT = {"afterSeconds": 180, "maxEntries": 20}


@pytest.fixture
def slow_auto_commit(api: Api) -> Iterator[None]:
    found = api.get("/api/queue/auto-commit")
    api.put("/api/queue/auto-commit", DEFAULT_AUTO_COMMIT)
    try:
        yield
    finally:
        pending = [entry["id"] for entry in api.get("/api/queue?status=pending")]
        if pending:
            api.post("/api/queue/reject", {"ids": pending})
        api.put("/api/queue/auto-commit", {key: found[key] for key in DEFAULT_AUTO_COMMIT})


def test_rename_attachment(unlocked_page: Page, api: Api, slow_auto_commit: None) -> None:
    page = unlocked_page
    attachments = cell(page, ITEM, "attachments")
    settle(page)
    attachments.click(button="right")
    menu = page.get_by_role("menu")
    rename = menu.get_by_role("menuitem", name="Rename attachments")
    expect(rename).to_be_visible()
    header = page.locator(".ag-header-cell[col-id='attachments']")
    ## the band shows revisionDate too, the date of the last seeding, which would change the image
    page.locator(".ag-row .ag-cell[col-id='revisionDate']").evaluate_all(
        "cells => cells.forEach(cell => cell.setAttribute('data-shot-hide', ''))"
    )
    shot(
        page,
        "rename-attachment-menu",
        frame="band",
        around=[header, attachments, menu],
        highlight=[rename],
    )

    rename.click()
    dialog = page.get_by_role("dialog", name=f"Attachments of {ITEM}")
    expect(dialog.get_by_role("listitem")).to_have_count(1)
    line = dialog.get_by_role("listitem", name=OLD, exact=True)
    rename_button = line.get_by_role("button", name="Rename")
    expect(rename_button).to_be_enabled()
    shot(page, "rename-attachment-dialog", frame="box", around=[dialog], highlight=[rename_button])

    rename_button.click()
    field = dialog.get_by_label(f"New name for {OLD}")
    expect(field).to_have_value(OLD)
    save = dialog.get_by_role("button", name="Save")
    expect(save).to_be_disabled()
    field.fill(NEW)
    expect(field).to_have_value(NEW)
    expect(save).to_be_enabled()
    shot(
        page,
        "rename-attachment-new-name",
        frame="box",
        around=[dialog],
        highlight=[(field, "1"), (save, "2")],
    )

    save.click()
    expect(dialog).to_be_hidden()
    attachments.click(button="right")
    page.get_by_role("menu").get_by_role("menuitem", name="Rename attachments").click()
    queued = dialog.get_by_text(f'Rename to "{NEW}" is queued')
    expect(queued).to_be_visible()
    expect(line.get_by_role("button", name="Rename")).to_be_disabled()
    [entry] = api.get("/api/queue?status=pending")
    assert entry["operation"]["kind"] == "renameAttachment"
    shot(page, "rename-attachment-queued", frame="box", around=[dialog], highlight=[queued])
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).to_be_hidden()
