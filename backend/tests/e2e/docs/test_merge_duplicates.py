"""The how-to on finding and merging duplicates (docs/how-to/merge-duplicates.md), one shot per
step on the fixture's pairs Bookstore and Bookstore (old), Pizza place and Pizza place (copy).
Every test stops before its last click (Merge, Move to trash), so the vault stays as seeded.
"""

import re

from playwright.sync_api import Locator, Page, expect
from support.pages import ROW, search, settle

from tests.support.docs_shots import hide_revision_dates, shot

KEEP = "Bookstore"
OLD = "Bookstore (old)"
PIZZA = "Pizza place"
COPY = "Pizza place (copy)"


def name_cell(page: Page, name: str) -> Locator:
    return page.locator(f"{ROW} .ag-cell[col-id='name']").get_by_text(name, exact=True)


def row_of(page: Page, name: str) -> Locator:
    row_id = name_cell(page, name).locator("xpath=ancestor::*[@row-id][1]").get_attribute("row-id")
    return page.locator(f"{ROW}[row-id='{row_id}']")


def row_index(page: Page, name: str) -> int:
    return int(row_of(page, name).get_attribute("row-index") or "-1")


def test_sort_by_name(unlocked_page: Page) -> None:
    page = unlocked_page
    ## the grid sorts by name from the start
    header = page.locator(".ag-header-row-column .ag-header-cell[col-id='name']")
    expect(header).to_have_attribute("aria-sort", "ascending")
    settle(page)
    expect(name_cell(page, KEEP)).to_be_visible()
    expect(name_cell(page, OLD)).to_be_visible()
    assert row_index(page, OLD) == row_index(page, KEEP) + 1
    hide_revision_dates(page)
    page.mouse.move(0, 0)
    ## a row is wider than the viewport, its name cell marks it
    pair = [name_cell(page, KEEP), name_cell(page, OLD)]
    shot(
        page,
        "merge-duplicates-sorted",
        frame="band",
        around=[header, *pair],
        highlight=[(header, "1"), *pair],
    )


def test_search_for_the_site(unlocked_page: Page) -> None:
    page = unlocked_page
    box = page.get_by_label("Search", exact=True)
    search(page, "bookstore")
    hide_empty = page.get_by_label("Hide empty columns")
    hide_empty.check()
    settle(page)
    expect(page.locator(ROW)).to_have_count(2)
    expect(name_cell(page, KEEP)).to_be_visible()
    expect(name_cell(page, OLD)).to_be_visible()
    hide_revision_dates(page)
    page.mouse.move(0, 0)
    switch = page.locator("label").filter(has=hide_empty)
    try:
        shot(
            page,
            "merge-duplicates-search",
            frame="band",
            around=[box, name_cell(page, OLD), name_cell(page, KEEP)],
            highlight=[(box, "1"), (switch, "2")],
        )
    finally:
        hide_empty.uncheck()


def test_merge_into_item(unlocked_page: Page) -> None:
    page = unlocked_page
    search(page, OLD)
    name_cell(page, OLD).click(button="right")
    page.get_by_role("menuitem", name="Merge into item…").click()
    dialog = page.get_by_role("dialog", name=f"Merge {OLD} into another item")
    target = dialog.get_by_label("Target item")
    target.fill(KEEP)
    page.get_by_role("option", name=re.compile(rf"^{KEEP}(?! \()")).click()
    expect(target).to_have_value(KEEP)
    mapping = dialog.get_by_role("table", name="Mapping")
    expect(mapping).to_be_visible()
    expect(dialog.get_by_role("columnheader", name=f"Into {KEEP}")).to_be_visible()
    ## the target holds a username and a password, so these go to new custom fields by default
    username = dialog.get_by_role("combobox", name="Target for login.username")
    password = dialog.get_by_role("combobox", name="Target for login.password")
    expect(username).to_have_text("fields.username")
    expect(password).to_have_text("fields.password")
    for combobox in (username, password):
        combobox.click()
        page.get_by_role("option", name="Don't move", exact=True).click()
        expect(combobox).to_have_text("Don't move")
    uris = dialog.get_by_role("radiogroup", name="List login.uris")
    expect(uris.get_by_role("radio", name="Add to the list")).to_be_checked()
    expect(dialog.get_by_role("combobox", name="Target for notes")).to_have_text("notes")
    merge = dialog.get_by_role("button", name="Merge", exact=True)
    expect(merge).to_be_enabled()
    shot(
        page,
        "merge-duplicates-dialog",
        frame="box",
        around=[dialog],
        highlight=[(target, "1"), (username, "2"), (uris, "3"), (merge, "4")],
    )
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()


def test_trash_the_copy(unlocked_page: Page) -> None:
    page = unlocked_page
    search(page, "pizza")
    expect(page.locator(ROW)).to_have_count(2)
    tick = row_of(page, COPY).get_by_role("checkbox")
    tick.check()
    bar = page.get_by_role("toolbar", name="Selected items")
    expect(bar.get_by_text("1 selected")).to_be_visible()
    trash = bar.get_by_role("button", name="Move to trash")
    hide_revision_dates(page)
    page.mouse.move(0, 0)
    shot(
        page,
        "merge-duplicates-trash",
        frame="band",
        around=[name_cell(page, PIZZA), name_cell(page, COPY), bar],
        highlight=[(tick, "1"), (trash, "2")],
    )
    bar.get_by_role("button", name="Clear").click()
    expect(bar).to_be_hidden()
