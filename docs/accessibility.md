# Accessibility statement

bwtidy aims to meet level AA of WCAG 2.2. It is beta software with one
maintainer, so this statement says what has been checked, what has not and
what is known to fall short. It describes those checks and claims no
conformance to WCAG or any other standard.

It was last reviewed on 2026-12-25 and covers these parts of bwtidy:

- the web UI
- the demo's start page with its usage stats, and the demo banner over the app
- the docs site

## Commitment

An accessibility barrier is a bug. It is reported, fixed and tested like any
other bug, and a fix comes with a test where the test tools can show it.
There is no promise of a response time (see
[CONTRIBUTING.md](https://github.com/tnek213/bwtidy/blob/main/CONTRIBUTING.md)).

## Not audited

No accessibility audit has been done, and no person has used bwtidy with a
screen reader. The UI is built with MUI and AG Grid, which bring keyboard and
screen reader support of their own. The parts above were checked with these
tools:

- axe-core with the WCAG 2.2 A and AA rules and axe's best practices, in the
  light and the dark color mode. It runs on every page, menu and dialog of the
  web UI. On the docs site it runs on the home page and one page of each
  section of the navigation. It also runs there on search results and a
  missing page. On the demo it runs on the start page with usage data and on
  the banner.
- The browser's accessibility tree of the web UI, checked page by page.
- Browser tests that press only keys: log in, find, edit, reveal and hide a
  value, the header and cell menus, every app bar menu and dialog, approve and
  reject on the Queue, restore from the Change log.
- The skip link, which the first Tab shows on every page with the app bar. It
  leads past the app bar to the page's content.
- Reflow at a width of 320 pixels (the same as a 1280 pixel window at 400%
  zoom). Every page of the web UI scrolls only up and down there, and its app
  bar and toolbar controls stay inside the window. The banners of the demo and
  the docs site wrap onto more lines.
- Non-text contrast of at least 3:1 in both color modes. It is measured on
  the focus ring of four controls, on the border of an empty field and on an
  unchecked box.
- Focus not obscured. A test tabs through the Vault page and checks that the
  app bar, the grid headers and the pinned columns never hide the whole
  focused control.

The pages of the web UI, four pages of the docs site and the demo's start
page were also checked by hand in a window zoomed to 200%. The tests above run
in Chromium in the project's checks.

These tests find many barriers but not all, and no virtual or real screen
reader was run. Treat everything below as the result of those checks.

## What works

- Everything can be done with the keyboard. Tab and Shift+Tab move between
  controls, every control shows a focus ring and Escape closes a menu or a
  dialog and returns the focus to what opened it.
- The grid is one stop for Tab. The arrow keys move between its cells and
  headers and Tab leaves it. The context menu key or Shift+F10 opens the cell
  menu and the header menu, which also hold the actions that are otherwise
  small buttons in a cell (such as Reveal value). The keys are listed in the
  [Keyboard section of the UI reference](reference/ui.md#keyboard).
- A cell that carries a mark shown in color or in a tooltip (a queued change,
  a field to fill in, a failed save) gives it as a description once it has the
  focus. A masked value reads as Hidden, and a revealed one is read out.
- The pages have landmarks and a heading, tables have named headers and the
  Queue names its pending count.
- A write that starts or ends and new proposals from an agent are announced.
  Failures come as alerts.
- Text and controls pass axe's contrast rules (4.5:1 for text) in the light
  and the dark color mode, except for the one case listed below.
- A color mode menu offers System, Light and Dark.
- A picture on the docs site that opens larger is named after the picture.

## Known limitations

- A cell in edit mode is announced as "Input Editor", without the column it
  belongs to.
- A column header says its short name (such as username), not its group (such
  as Login) as AG Grid shows the group in a header row above.
- The build commit after the title in the app bar is faint on purpose (1.8:1).
  The About page shows it in full contrast.
- MUI's hover tint on a text button in the primary blue gives 4.4:1 in the
  light mode, just under 4.5:1.
- After Commit is pressed the button goes away, and the keyboard focus falls
  back to the start of the page.
- The explanation of an operation in the Change log is a hover tooltip on a
  cell. A screen reader gets it as the cell's description, but Tab does not
  reach it.
- Menus, popovers and tooltips sit outside the page's landmarks, as MUI places
  them.
- The vault grid and the tables of the web UI scroll sideways in a narrow
  window, as their rows need their columns side by side.

## Known gaps

These parts have not been checked:

- Any screen reader, real or virtual.
- Browsers other than Chromium.
- The pages of the docs site beyond the ones named above.
- The demo's charts, as its scan runs without their scripts.
- Non-text contrast beyond the controls named above, such as icons and the
  states of other controls.
- Focus not obscured beyond the Vault page.
- Text spacing, and content that shows on hover or focus beyond the tooltips
  named above.
- Every path through a page with the keyboard.

## Browsers

Neither MUI nor AG Grid, nor bwtidy, names a list of supported browsers or
screen readers for accessibility. The browser tests run in Chromium. bwtidy
has not been checked with any screen reader.

## Report a barrier

[Open an issue with the Accessibility barrier form](https://github.com/tnek213/bwtidy/issues/new?template=accessibility.yml).
It asks for the page, what you tried to do and what got in the way. It also
asks for the browser and assistive technology you use. Never paste vault
contents, secrets or backups into an issue.
