"""Accessibility contrast on the demo pages in both color schemes."""

from pathlib import Path

from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import Browser, Page, expect

from tests.browser import browser, html_page
from tests.test_gateway import open_env, quick, tmp_path
from tests.test_stats import MIDNIGHT, seed, stats_env

__all__ = ["browser", "quick", "tmp_path"]

AXE_OPTIONS = {
    "runOnly": {
        "type": "tag",
        "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"],
    },
    "resultTypes": ["violations"],
}

AXE_RUN = """async (options) => {
    const results = await axe.run(document, options)
    return results.violations.flatMap(violation => violation.nodes
        .map(node => `${violation.id} (${violation.help}) at ${node.target.join(' ')}: `
            + node.failureSummary.replace(/\\s+/g, ' ')))
}"""


def check(page: Page, view: str) -> None:
    axe = Axe()
    found: list[str] = []
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        page.evaluate(axe.axe_script)
        lines = page.evaluate(AXE_RUN, AXE_OPTIONS)
        found += [f"{view} ({scheme}): {line}" for line in lines]
    assert not found, "axe found violations:\n" + "\n".join(found)


def test_the_demo_start_page_passes_axe(tmp_path: Path, browser: Browser) -> None:
    with stats_env(tmp_path) as env:
        env.demo.usage._now = lambda: MIDNIGHT
        seed(env, MIDNIGHT)
        html = env.request("GET", "/demo").text
    with html_page(browser, html, 1280, 800) as page:
        expect(page.get_by_role("heading", name="Usage", exact=True)).to_be_visible()
        check(page, "start")


def test_the_demo_banner_passes_axe(tmp_path: Path, browser: Browser) -> None:
    with open_env(tmp_path) as env:
        html = env.request("GET", "/", env.start()).text
    html = html.replace('<div id="root"></div>', '<div id="root"><main><h1>Vault</h1></main></div>')
    with html_page(browser, html, 1280, 800) as page:
        expect(page.get_by_role("button", name="End demo")).to_be_visible()
        check(page, "banner")
