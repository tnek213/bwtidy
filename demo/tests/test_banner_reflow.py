"""The demo banner over the app (dev/demo.md, The banner) in Chromium: at 320 pixels (WCAG
1.4.10, reflow) its text wraps and End demo moves under it, nothing scrolls sideways, and the app
below fills the rest of the window without a second scroll bar.

The page is the one the demo serves at /, from the wrapper as in test_gateway.py. Its empty root
gets a stand-in for the app's shell, which is 100vh high like the frontend's.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect

from tests.browser import browser, html_page
from tests.test_gateway import Env, open_env, quick, tmp_path

## the fixtures of test_gateway.py and browser.py, used here by their names
__all__ = ["browser", "quick", "tmp_path"]

ROOT = '<div id="root"></div>'
SHELL = '<div id="root"><div style="height: 100vh">The app</div></div>'


@pytest.fixture
def app_html(tmp_path: Path) -> Iterator[str]:
    with open_env(tmp_path) as env:
        yield demo_page(env)


def demo_page(env: Env) -> str:
    page = env.request("GET", "/", env.start()).text
    assert ROOT in page
    return page.replace(ROOT, SHELL)


def right_edges(page: Page) -> dict[str, float]:
    return page.evaluate(
        """() => Object.fromEntries(['#demo-banner span', '#demo-banner button'].map((s) => {
            const box = document.querySelector(s).getBoundingClientRect()
            return [s, box.left < 0 ? -1 : box.right]
        }))"""
    )


def assert_app_fills_the_rest(page: Page, height: int) -> None:
    banner = page.locator("#demo-banner").bounding_box()
    shell = page.locator("#root > div").bounding_box()
    assert banner is not None and shell is not None
    assert shell["y"] == pytest.approx(banner["y"] + banner["height"], abs=1)
    assert shell["y"] + shell["height"] == pytest.approx(height, abs=1)
    assert page.evaluate("() => document.documentElement.scrollHeight") <= height


def test_the_banner_wraps_at_320_pixels_and_the_app_fills_the_rest(browser: Browser, app_html: str):
    with html_page(browser, app_html, 320, 640) as page:
        text = page.locator("#demo-banner span")
        button = page.get_by_role("button", name="End demo")
        expect(text).to_be_visible()
        expect(button).to_be_visible()
        assert all(0 < right <= 320 for right in right_edges(page).values()), right_edges(page)
        assert text.evaluate("e => e.scrollWidth <= e.clientWidth")
        text_box = text.bounding_box()
        button_box = button.bounding_box()
        assert text_box is not None and button_box is not None
        assert button_box["y"] >= text_box["y"] + text_box["height"]
        assert page.evaluate("() => document.documentElement.scrollWidth") <= 320
        assert_app_fills_the_rest(page, 640)


def test_the_banner_is_one_slim_line_in_a_wide_window(browser: Browser, app_html: str):
    with html_page(browser, app_html, 1280, 800) as page:
        banner = page.locator("#demo-banner").bounding_box()
        text = page.locator("#demo-banner span").bounding_box()
        button = page.get_by_role("button", name="End demo").bounding_box()
        assert banner is not None and text is not None and button is not None
        assert banner["height"] <= 40
        assert button["x"] > text["x"] + text["width"]
        assert_app_fills_the_rest(page, 800)
