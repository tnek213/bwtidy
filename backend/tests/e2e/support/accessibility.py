"""Browser checks shared by the app and the docs site."""

from collections.abc import Callable
from typing import Literal

from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import Locator, Page

type Scheme = Literal["light", "dark"]
SCHEMES: tuple[Scheme, ...] = ("light", "dark")
## the page's background in each, set once MUI has switched its theme
BACKGROUNDS = {"light": "rgb(255, 255, 255)", "dark": "rgb(18, 18, 18)"}
## WCAG 2.2 A and AA and axe's best practices (landmarks, headings, unique names)
AXE_OPTIONS = {
    "runOnly": {
        "type": "tag",
        "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"],
    },
    "resultTypes": ["violations"],
}
## (rule, selector of the element, why it stays): violations bwtidy keeps, for that element only
KEPT = [
    ## the build commit after the title is faint on purpose: it changes with every commit, and
    ## the About page shows the version and the commit in full contrast
    ("color-contrast", "header [data-shot-hide]"),
    ## a menu, a popover and a tooltip are layers over the page that MUI puts at the end of the
    ## body, outside the landmarks, and belong to the control that opened them
    ("region", ".MuiPopover-root *, .MuiPopper-root, .MuiPopper-root *"),
]
## AG Grid 37's hidden header cell above its selection column, which no option can fill: the
## grid makes that column itself and gives it no column group, so the cell stays empty
SELECTION_HEADER = ("empty-table-header", '.ag-header-aria-cell[aria-colindex="1"]')
## runs axe and answers its violations as lines, without the ones KEPT allows
AXE_RUN = """async ([options, kept]) => {
    const results = await axe.run(document, options)
    const allowed = (rule, node) => kept.some(([id, selector]) => {
        const target = node.target.at(-1)
        if (typeof target !== 'string') return false
        const element = document.querySelector(target)
        return id === rule && element !== null && element.matches(selector)
    })
    return results.violations.flatMap(violation => violation.nodes
        .filter(node => !allowed(violation.id, node))
        .map(node => `${violation.id} (${violation.help}) at ${node.target.join(' ')}: `
            + node.failureSummary.replace(/\\s+/g, ' ')))
}"""
## true once no transition or finite animation runs (a menu that grows, a dialog that fades in)
SETTLED = """() => document.getAnimations().every(animation =>
    animation.playState !== 'running' || animation.effect?.getTiming().iterations === Infinity)"""


def app_scheme(page: Page, scheme: Scheme) -> None:
    page.wait_for_function(
        "color => getComputedStyle(document.body).backgroundColor === color",
        arg=BACKGROUNDS[scheme],
    )


class Axes:
    """Runs axe on views and keeps what it found, so one run names every violation."""

    def __init__(
        self, page: Page, wait_for_scheme: Callable[[Page, Scheme], None] = app_scheme
    ) -> None:
        self.wait_for_scheme = wait_for_scheme
        self.page = page
        self.axe = Axe()
        self.found: list[str] = []
        self.kept = KEPT

    def scan(self, view: str) -> None:
        """Run axe on the page as it is now, in the light and in the dark color mode."""
        page = self.page
        ## off every control, so no hover tint is in the colors axe measures
        page.mouse.move(0, 0)
        for scheme in SCHEMES:
            page.emulate_media(color_scheme=scheme)
            self.wait_for_scheme(page, scheme)
            page.wait_for_function(SETTLED)
            page.evaluate(self.axe.axe_script)
            lines = page.evaluate(AXE_RUN, [AXE_OPTIONS, self.kept])
            self.found += [f"{view} ({scheme}): {line}" for line in lines]
        page.emulate_media(color_scheme="light")

    def check(self) -> None:
        assert not self.found, "axe found violations:\n" + "\n".join(self.found)


## the contrast of an element or its pseudo-element against the background it
## stands on: the backgrounds of it and its ancestors laid over each other, down to the first opaque
## one, and a see-through color laid over that background (WCAG 2.2, relative luminance)
CONTRAST = """(element, [property, pseudo]) => {
    const parse = (color) => {
        if (!color.startsWith('rgb')) throw new Error(`Expected RGB, got ${color}`)
        const parts = color.match(/[\\d.]+/g).map(Number)
        return [parts[0], parts[1], parts[2], parts.length > 3 ? parts[3] : 1]
    }
    const over = (top, bottom) =>
        [0, 1, 2].map((i) => top[i] * top[3] + bottom[i] * (1 - top[3])).concat(1)
    const layers = []
    const style = getComputedStyle(element, pseudo)
    const outside = property === 'outlineColor' && parseFloat(style.outlineOffset) >= 0
    for (let node = outside ? element.parentElement : element; node; node = node.parentElement) {
        const color = parse(getComputedStyle(node).backgroundColor)
        if (color[3] > 0) layers.unshift(color)
        if (color[3] >= 1) break
    }
    const background = layers.reduce((below, color) => over(color, below), [255, 255, 255, 1])
    const foreground = over(parse(style[property]), background)
    const luminance = (color) => {
        const [r, g, b] = color.slice(0, 3).map((value) => {
            const c = value / 255
            return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
        })
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    }
    const [light, dark] = [luminance(foreground), luminance(background)].sort((a, b) => b - a)
    return (light + 0.05) / (dark + 0.05)
}"""


def contrast(locator: Locator, prop: str = "color", pseudo: str | None = None) -> float:
    return locator.evaluate(CONTRAST, [prop, pseudo])
