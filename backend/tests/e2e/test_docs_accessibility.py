"""Axe on the home page, each section of the docs, search results and a missing page."""

import re

import pytest
from playwright.sync_api import Page, expect
from support.accessibility import Axes, Scheme

PAGES = [
    "/docs/",
    "/docs/tutorial/first-cleanup/",
    "/docs/how-to/run/",
    "/docs/reference/ui/",
    "/docs/explanation/overview/",
    "/docs/contributing/",
    "/docs/no-such-page/",
]


def docs_scheme(page: Page, scheme: Scheme) -> None:
    name = "default" if scheme == "light" else "slate"
    expect(page.locator("body")).to_have_attribute("data-md-color-scheme", name)


@pytest.mark.parametrize("address", PAGES)
def test_docs_pages_pass_axe(page: Page, address: str) -> None:
    response = page.goto(address)
    assert response is not None
    assert response.status == (404 if address == "/docs/no-such-page/" else 200)
    axes = Axes(page, docs_scheme)
    axes.scan(address)
    axes.check()


def test_docs_search_results_pass_axe(page: Page) -> None:
    page.goto("/docs/")
    page.keyboard.press("/")
    page.get_by_placeholder("Search").fill("backup")
    expect(page.get_by_text(re.compile(r"^\d+ results$"))).to_be_visible()
    expect(page.get_by_role("option").first).to_be_visible()
    axes = Axes(page, docs_scheme)
    axes.scan("search results")
    axes.check()
