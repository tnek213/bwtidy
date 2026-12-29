# Layers and their rules

Linters in `scripts/ci` hold the layers, so a change that breaks one fails
before it lands. A change that breaks a rule moves the import to the layer it
belongs in. When the rule itself is what changes, the config file and this
page change in the same commit ([Changing the
architecture](#changing-the-architecture)).

## The backend's contracts

The backend's rules are the contracts of `[tool.importlinter]` in
`backend/pyproject.toml`. import-linter checks them
(`uv run --locked lint-imports` in `backend/`). A contract holds for indirect
imports too, so a chain through other modules breaks it just like a direct
import. The contracts are these:

- "Layers of the worker" orders the fifteen rungs of
  [The tiers of the worker](backend.md#the-tiers-of-the-worker) from `main.py`
  down to the basics. The modules of a package may import each other but the
  flat modules that share a rung never do.
- "The gateway takes only basics from the worker" lets `gateway/` import no
  rung but the Foundation (`stats/` among it). Of those it never imports
  `db.py` or `stats/report.py`.
- "Route modules are independent" means that no route module of `api/`
  imports another. Of `api/` they import only `api/deps.py` and
  `api/app_state.py` as well as `api/errors.py` and `api/sections.py`.
- "bw knows no vocabulary" means that `bw/` imports nothing of `items/`,
  `sections/` or `vault/`.
- "The vocabulary knows no state and no bw" covers `operations.py` with
  `sections/` and `items/`. They import nothing of `bw/` and nothing of the
  state in `vault/`, `writes/` and `queue/`.
- "The pattern engine imports nothing of bwtidy" means that `patterns/`
  imports no other module or package of bwtidy. It is ready to be extracted
  as a dependency. `backend/tests/repo/test_pattern_engine_alone.py` also
  checks that it imports nothing outside the standard library.

## The frontend's rules

A directory under `frontend/src` imports itself and the tiers below it. A page
never imports another page, and `theme/` imports nothing.

```pikchr alt="The frontend's tiers from App.tsx and main.tsx on top through the ten page directories, commit/ and shared/ down to api/. theme/ stands beside the lower three tiers as a leaf."
$x0 = 1.5
$w = 5.4
$g = 0.1
$t = 1.2
$p = ($w - 4 * $g) / 5
$n = $w - $t - $g
boxht = 0.36

text "Entry" ljust at (0, 0)
box "App.tsx, main.tsx" wid $w with .w at ($x0, 0)

text "Pages" ljust at (0, -0.73)
box "about/" wid $p with .w at ($x0, -0.5)
move $g
box "appbar/" wid $p
move $g
box "backups/" wid $p
move $g
box "changelog/" wid $p
move $g
box "grid/" wid $p
box "queue/" wid $p with .w at ($x0, -0.96)
move $g
box "session/" wid $p
move $g
box "settings/" wid $p
move $g
box "statistics/" wid $p
move $g
box "templates/" wid $p

text "Commit tracker" ljust at (0, -1.46)
box "commit/" wid $n with .w at ($x0, -1.46)

text "Shared" ljust at (0, -1.96)
box "shared/" wid $n with .w at ($x0, -1.96)

text "API" ljust at (0, -2.46)
box "api/" wid $n with .w at ($x0, -2.46)

box "theme/" "a leaf" wid $t ht 1.36 with .w at ($x0 + $n + $g, -1.96)
```

The frontend's rules live in three config files under `frontend/`:

- `frontend/.dependency-cruiser.cjs` (`npm run lint:deps`) holds the tiers.
  Only `App.tsx` and `main.tsx` import a page's `*Page.tsx`. No cycle is
  allowed, and a type-only import counts.
- `frontend/knip.json` (`npm run lint:exports`) allows no file, export or type
  that nothing uses. The test files are entries besides `main.tsx`.
- `frontend/.oxlintrc.json` (`npm run lint`) runs oxlint with the import rules
  and `consistent-type-imports`. The import rules forbid a cycle, a self
  import and a duplicate import.

## Tests are exempt

The rules hold for the production code. A test may import what it tests from
anywhere. So may `test-utils.tsx` and `test-setup.ts` as well as a page's
test support such as `grid/testSupport.tsx`. No production file imports any of
them.

## Changing the architecture

The layers, the packages and the contracts that hold them are the
maintainers' choice. They are never the side effect of a change. A change fits
into them, so a new module goes where [Where a new thing
goes](new-code.md#where-a-new-thing-goes) says and a new import follows the
layers.

When a change does not fit, it waits for the maintainers to change the
architecture. That change updates these pages and the contract in one
commit with the reason beside the rule. It lands before the change that needs
it or together with it.

An ADR in `dev/adr/` records each such decision with its reason and the
options worth remembering. The ADRs never contradict these pages. A change
that overturns one replaces it in the same commit.

A contract is never loosened to let a change pass. That means no new ignore or
exception in a contract and no modules merged to break a cycle. It also means
no import moved into a function or under `TYPE_CHECKING` to hide it.

A review judges the code against these pages, and code that breaks them is a
defect. Another way to organize the code is a proposal for the maintainers
rather than a defect. Nothing moves until they take it.

These are the contracts and what runs each:

- The `[tool.importlinter]` contracts in `backend/pyproject.toml`, run by
  `uv run --locked lint-imports`.
- `frontend/.dependency-cruiser.cjs`, run by `npm run lint:deps`.
- `frontend/knip.json`, run by `npm run lint:exports`.
- `backend/tests/repo/test_package_surfaces.py`, one rule for the `__init__`
  of every package.
- `backend/tests/repo/test_architecture_doc.py`, which checks that the
  overview and its pages name every package, top-level module and frontend
  directory, that their paths exist and that every page is in the nav.
