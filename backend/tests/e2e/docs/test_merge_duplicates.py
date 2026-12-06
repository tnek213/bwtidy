"""Merge into item… in the cell menu and its dialog (docs/spec.md, Normalizing). The dialog is
closed without a merge, so the vault stays as seeded.
"""

from playwright.sync_api import Page, expect
from support.pages import cell, settle

from tests.support.docs_shots import shot

SOURCE = "Hardware store"
TARGET = "Pharmacy"


def test_merge_duplicates(unlocked_page: Page) -> None:
    page = unlocked_page
    settle(page)
    cell(page, SOURCE, "name").click(button="right")
    page.get_by_role("menuitem", name="Merge into item…").click()
    dialog = page.get_by_role("dialog", name=f"Merge {SOURCE} into another item")
    target = dialog.get_by_label("Target item")
    target.fill(TARGET)
    page.get_by_role("option", name=TARGET).click()
    expect(target).to_have_value(TARGET)
    expect(dialog.get_by_role("table", name="Mapping")).to_be_visible()
    expect(dialog.get_by_role("columnheader", name=f"Into {TARGET}")).to_be_visible()
    uris = dialog.get_by_role("combobox", name="Target for login.uris")
    expect(uris).to_be_visible()
    merge = dialog.get_by_role("button", name="Merge", exact=True)
    expect(merge).to_be_enabled()
    shot(
        page,
        "merge-into-item",
        frame="box",
        around=[dialog],
        highlight=[(target, "1"), (uris, "2"), (merge, "3")],
    )
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
