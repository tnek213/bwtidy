"""Demo HTML in Chromium, for the tests that check how a page of the demo looks (reflow, contrast).

The page gets the HTML through set_content, so it loads nothing from the demo: no script, style
sheet or picture that the HTML names by its address.
"""

import contextlib
from collections.abc import Generator, Iterator

import pytest
from playwright.sync_api import Browser, Page, sync_playwright


## per module: Playwright's sync API keeps an event loop running in the thread while it is open,
## and asyncio.run of the tests in another module refuses to start inside it
@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@contextlib.contextmanager
def html_page(browser: Browser, html: str, width: int, height: int) -> Generator[Page]:
    """A page of the given size (CSS pixels) that shows the HTML."""
    context = browser.new_context(viewport={"width": width, "height": height})
    try:
        page = context.new_page()
        page.route("**/*", lambda route: route.abort())
        page.set_content(html)
        yield page
    finally:
        context.close()
