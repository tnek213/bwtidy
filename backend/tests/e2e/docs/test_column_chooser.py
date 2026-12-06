"""The column chooser with its two boxes per column (docs/spec.md, Grid, the Columns button): the
checkbox on the left shows or hides the column, the box on the right selects it for a merge.

One shot per step of docs/how-to/show-hide-columns.md. Hidden columns live in the page only, and
the Merge columns dialog is shot open and cancelled, so the vault stays as seeded.
"""

import re

from playwright.sync_api import Locator, Page, expect
from support.pages import pick

from tests.support.docs_shots import shot

COLUMN = "login.username"
GROUP = "Login"
## near duplicates of the dev vault, on Media PC and ThinkPad X1
SOURCE = "fields.user password"
TARGET = "fields.User password"
FIND = "user password"


def column_label(scope: Locator, name: str) -> Locator:
    return scope.locator("label").filter(has_text=re.compile(f"^{re.escape(name)}$"))


def row_of(checkbox: Locator) -> Locator:
    """The chooser's row of a column, its name with both boxes."""
    return checkbox.locator("xpath=ancestor::div[contains(@class, 'MuiStack-root')][1]")


def test_column_chooser(unlocked_page: Page) -> None:
    page = unlocked_page
    ## the open chooser hides the rest of the page from the accessibility tree
    button = page.get_by_role("button", name=re.compile(r"^Columns"), include_hidden=True)
    expect(button).to_have_text("Columns")
    button.click()
    chooser = page.locator(".MuiPopover-paper").filter(has=page.get_by_label("Find column"))
    group = chooser.get_by_role("group", name=GROUP)
    heading = group.locator("label").first
    heading_box = group.get_by_role("checkbox", name=GROUP, exact=True)
    shown = group.get_by_role("checkbox", name=COLUMN, exact=True)
    expect(heading_box).to_be_checked()
    expect(shown).to_be_checked()
    heading.evaluate("e => e.scrollIntoView({block: 'center'})")
    shot(
        page,
        "column-chooser-open",
        frame="box",
        around=[button, chooser],
        highlight=[(button, "1")],
    )

    ## step 2: hide one column
    shown.uncheck()
    expect(shown).not_to_be_checked()
    expect(button).to_have_text("Columns (1 hidden)")
    expect(heading_box).not_to_be_checked()
    expect(heading_box).to_have_attribute("data-indeterminate", "true")
    shot(
        page,
        "column-chooser-hide-column",
        frame="box",
        around=[button, chooser],
        highlight=[(column_label(group, COLUMN), "1"), (button, "2")],
    )

    ## step 3: the half checked heading hides the rest of the group
    shot(
        page,
        "column-chooser-hide-group",
        frame="box",
        around=[button, chooser],
        highlight=[(heading, "1")],
    )
    heading_box.click()
    expect(heading_box).not_to_be_checked()
    expect(heading_box).not_to_have_attribute("data-indeterminate", "true")
    expect(group.get_by_role("checkbox", checked=True)).to_have_count(0)
    expect(button).not_to_have_text("Columns (1 hidden)")

    ## step 4: Show all brings every column back
    show_all = chooser.get_by_role("button", name="Show all")
    expect(show_all).to_be_enabled()
    shot(
        page,
        "column-chooser-show-all",
        frame="box",
        around=[button, chooser],
        highlight=[(show_all, "1")],
    )
    show_all.click()
    expect(button).to_have_text("Columns")
    expect(heading_box).to_be_checked()
    expect(shown).to_be_checked()

    ## step 5: Find column narrows the list, in any letter case
    find = chooser.get_by_label("Find column")
    find.fill(FIND)
    fields = chooser.get_by_role("group", name="Custom fields")
    expect(column_label(fields, SOURCE)).to_be_visible()
    expect(column_label(fields, TARGET)).to_be_visible()
    expect(chooser.get_by_role("group")).to_have_count(1)
    shot(
        page, "column-chooser-find", frame="box", around=[button, chooser], highlight=[(find, "1")]
    )

    ## step 6: tick both for a merge
    source = fields.get_by_role("checkbox", name=f"Select {SOURCE} for merge", exact=True)
    target = fields.get_by_role("checkbox", name=f"Select {TARGET} for merge", exact=True)
    merge_selected = chooser.get_by_role("button", name="Merge selected columns")
    expect(merge_selected).to_be_disabled()
    target.check()
    source.check()
    expect(source).to_be_checked()
    expect(target).to_be_checked()
    expect(merge_selected).to_be_enabled()
    ## a merge box shows or hides nothing
    expect(button).to_have_text("Columns")
    ## the tooltip of the last box would cover a mark
    page.mouse.move(0, 0)
    expect(page.get_by_role("tooltip")).to_have_count(0)
    shot(
        page,
        "column-chooser-select-merge",
        frame="box",
        around=[button, chooser],
        highlight=[(row_of(target), "1"), (row_of(source), "2"), (merge_selected, "3")],
    )

    ## step 7: the dialog, shot open and never confirmed
    merge_selected.click()
    dialog = page.get_by_role("dialog", name="Merge columns")
    pick(page, "Target column", TARGET)
    target_column = dialog.get_by_role("combobox", name="Target column")
    expect(target_column).to_have_text(TARGET)
    expect(dialog).to_contain_text(f"{SOURCE} moves into {TARGET} in 1 item.")
    merge = dialog.get_by_role("button", name="Merge", exact=True)
    expect(merge).to_be_enabled()
    shot(
        page,
        "column-chooser-merge-dialog",
        frame="box",
        around=[dialog],
        highlight=[(target_column, "1"), (merge, "2")],
    )
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
