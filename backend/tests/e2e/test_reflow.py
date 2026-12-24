"""Reflow at 320 CSS pixels (WCAG 1.4.10, docs/reference/ui.md, App bar): the login page and every
page of the app fit a window 320 pixels wide without scrolling sideways, and every button of the
app bar and the grid's toolbar stays inside the window. The grid itself may scroll sideways in its
own box, as may a data table.

Nothing here writes to the vault.
"""

import re
from collections.abc import Callable

import pytest
from playwright.sync_api import Locator, Page, expect
from support.login import enter_account, log_in
from support.pages import grid

WIDTH = 320
HEIGHT = 640

## the visible elements whose right edge lies past the window, outside the grid and the tables
## (which may scroll sideways in their own box), as tag and class names only, never their text
OVERFLOWING = """width => [...document.body.querySelectorAll('*')]
    .filter((e) => !e.closest('.ag-root-wrapper, table, [role="tooltip"]'))
    .filter((e) => {
        const box = e.getBoundingClientRect()
        const style = getComputedStyle(e)
        return box.width > 0 && box.height > 0 && style.visibility !== 'hidden'
            && box.right > width + 1
    })
    .map((e) => e.tagName.toLowerCase() + '.' + [...e.classList].join('.'))"""


def assert_reflows(page: Page) -> None:
    """Nothing scrolls sideways: not the document and no box of the page."""
    width = page.evaluate("() => document.documentElement.scrollWidth")
    assert width <= WIDTH, page.evaluate(OVERFLOWING, WIDTH)
    assert page.evaluate(OVERFLOWING, WIDTH) == []


def assert_inside(buttons: Locator) -> None:
    """Every one of the buttons shows and lies inside the window."""
    assert buttons.count() > 0
    for button in buttons.all():
        expect(button).to_be_visible()
        box = button.bounding_box()
        assert box is not None
        name = button.get_attribute("aria-label") or button.inner_text()
        assert box["x"] >= 0 and box["x"] + box["width"] <= WIDTH, name


def app_bar_buttons(page: Page) -> Locator:
    return page.locator("header").get_by_role("button")


@pytest.fixture
def narrow_page(page: Page) -> Page:
    page.set_viewport_size({"width": WIDTH, "height": HEIGHT})
    return page


def test_the_login_page_reflows(narrow_page: Page):
    page = narrow_page
    enter_account(page)
    expect(page.get_by_role("heading", level=1)).to_be_visible()
    assert_reflows(page)


def open_vault(page: Page) -> None:
    page.get_by_role("button", name="Vault", exact=True).click()
    grid(page)


def open_types(page: Page) -> None:
    page.get_by_role("button", name="Types", exact=True).click()
    expect(page.get_by_role("tab", name="Templates")).to_be_visible()


def open_queue(page: Page) -> None:
    page.get_by_role("button", name=re.compile(r"^Queue")).click()
    expect(page.get_by_role("heading", name="Queue", level=2)).to_be_visible()


def open_change_log(page: Page) -> None:
    page.get_by_role("button", name="Change log", exact=True).click()
    expect(page.get_by_role("heading", name="Change log", level=2)).to_be_visible()


def open_settings(page: Page) -> None:
    page.get_by_role("button", name="More actions").click()
    page.get_by_role("menuitem", name="Settings").click()
    expect(page.get_by_role("heading", name="Settings", level=2)).to_be_visible()


def open_statistics(page: Page) -> None:
    open_types(page)
    page.get_by_role("tab", name="Datatypes").click()
    page.get_by_role("button", name="Pattern limits and statistics").click()
    expect(page.get_by_role("heading", name="Statistics", level=2)).to_be_visible()


def open_about(page: Page) -> None:
    page.get_by_role("button", name="More actions").click()
    page.get_by_role("menuitem", name="About").click()
    expect(page.get_by_role("heading", name="About", level=2)).to_be_visible()


PAGES: dict[str, Callable[[Page], None]] = {
    "Vault": open_vault,
    "Types": open_types,
    "Queue": open_queue,
    "Change log": open_change_log,
    "Settings": open_settings,
    "Statistics": open_statistics,
    "About": open_about,
}


def test_every_page_of_the_app_reflows_and_keeps_its_bar_buttons_inside(narrow_page: Page):
    page = narrow_page
    enter_account(page)
    log_in(page)
    grid(page)
    failures: dict[str, str] = {}
    for name, open_page in PAGES.items():
        open_page(page)
        try:
            assert_reflows(page)
            assert_inside(app_bar_buttons(page))
        except AssertionError as error:
            failures[name] = str(error)
    assert failures == {}, "\n".join(f"{name}: {error}" for name, error in failures.items())


def test_the_grid_toolbar_keeps_its_controls_inside(narrow_page: Page):
    page = narrow_page
    enter_account(page)
    log_in(page)
    grid(page)
    toolbar = page.get_by_role("button", name="New item").locator("xpath=..")
    assert_inside(toolbar.get_by_role("button"))
    assert_inside(toolbar.get_by_role("combobox"))
    assert_inside(toolbar.get_by_role("searchbox"))
    ## a switch's own input is three times as wide as its thumb, so the check takes its label
    assert_inside(toolbar.locator(".MuiFormControlLabel-root"))
