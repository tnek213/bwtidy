# Where new code and tests go

A new thing goes where this page says, so it fits the layers
([Layers and their rules](layers.md)) without a change of the architecture.

## Where a new thing goes

- An operation kind has its model in `operations.py`. It joins the union
  `Operation` there and gets a branch in `touched` and in `item_ids`. Its
  check goes in `_check_op` of `writes/check.py`. The function that applies it
  lives in the `writes/` module of its kind with its entry in `APPLY` of
  `writes/path.py`. When it computes an item it also gets a planner in
  `writes/planners.py`. Its `diff` and `summarize` go in `queue/view.py` and
  it needs an entry in `MINIMAL_OPERATIONS` of
  `tests/support/queue_helpers.py`.

    In the frontend it gets a builder in `api/operations.ts` and a label in
    `shared/operationLabels.ts`. If the agent may ask for it, it also gets a
    propose tool in `mcp/propose_tools.py` with its description in
    `mcp/texts.py` and its line in `TOOLS` of `mcp/server.py`. Every
    chain ends with `assert_never`, so a forgotten branch fails the type
    check. A forgotten entry in `APPLY` fails
    `tests/unit/writes/test_path.py`.

- A tool note section is one module in `sections/` that fills in a
  `SectionRules`. Its name goes into `Section` and `SECTIONS` and its change
  models into `SectionChange` (all in `sections/__init__.py`). It needs a
  route module in `api/` that saves through `queue_changes` and reads the
  section as the saves under way leave it (both in `api/sections.py`). It
  also needs its page or tab.
- A route goes in the `api/` module of its resource or in a new module whose
  router `main.create_app` includes. It takes `Session` from `api/deps.py` and
  reaches the parts through `app_state(request)`. It raises domain errors,
  which `api/errors.py` answers. What two route modules need goes into
  `api/deps.py`.
- A name that the gateway and the worker (or the frontend) both read goes into
  `protocol.py`. A cookie, a header and a file of the account directory are
  such names.
- A page is a directory under `frontend/src` with its components and its
  rules. The fetchers it needs go in the `api/` module of their resource. It
  also gets a value of `Page` in `appbar/AppBar.tsx` and a line in the page
  switch of `App.tsx`. A rule that two pages need goes into `shared/`.
- A dialog is a file in the directory of its page. A dialog of the grid is a
  file in `grid/dialogs/` named for the dialog, with a case in the
  `GridDialog` or `NormalizeDialog` switch of `grid/dialogs/index.tsx`.
- A setting goes where [the picture below](#where-a-setting-goes) leads.
- A test goes where [Tests](#tests) says. A helper that two test files share
  goes into a support module and never into a test.

### Where a setting goes

```graphviz alt="A setting of the deployment is an environment variable read in config.py or gateway/settings.py and named in example.env. A setting of the user lives in the tool note as a section when it travels with the vault, like the generator's. It lives in the SQLite settings table when it belongs to the account on this machine, like the auto-commit numbers and the date format. It lives in a cookie or localStorage when it belongs to the browser, like the color mode."
digraph {
  nodesep=0.3
  ranksep=0.4
  fontname="sans-serif"
  node [fontname="sans-serif" fontsize=13 shape=box style="rounded,filled" fillcolor="#ffffff" color="#5c6bc0" margin="0.12,0.06"]
  edge [fontname="sans-serif" fontsize=12 color="#455a64"]
  setting [label="A new setting" fillcolor="#e8eaf6"]
  whose [label="Whose setting is it?"]
  belongs [label="What does it belong to?"]
  node [fillcolor="#f1f8e9" color="#558b2f"]
  env [label="An environment variable\nread in config.py or\ngateway/settings.py,\nnamed in example.env"]
  note [label="A section of the\ntool note, like\nthe generator's"]
  sqlite [label="The SQLite settings\ntable, like the\nauto-commit numbers\nand the date format"]
  browser [label="A cookie or\nlocalStorage, like\nthe color mode"]
  setting -> whose
  whose -> env [label=" the deployment's"]
  whose -> belongs [label=" the user's"]
  belongs -> note [label=" the vault"]
  belongs -> sqlite [label=" the account on\n this machine"]
  belongs -> browser [label=" the browser"]
}
```

## Tests

- Unit tests (`scripts/ci`) live in `backend/tests/unit` and cover logic and
  routes. They mirror the packages and are named after the module, like
  `tests/unit/writes/test_path.py` for `writes/path.py`. They use
  `tests/support/fake_bw.py` in place of bw serve and build the app from one
  `AppEnv` (`tests/support/app_env.py`).
- Frontend tests (`scripts/ci`) are vitest's `*.test.tsx` next to the code.
  The grid's builder and renderer are in `grid/testSupport.tsx`.
- Script tests (`scripts/ci`) live in `backend/tests/scripts` and cover what
  the files in `scripts/` do. They load a script by name through
  `load_script` (`tests/scripts/conftest.py`).
- Repo tests (`scripts/ci`) live in `backend/tests/repo` and check the facts
  that span files. They check the architecture pages
  (`tests/repo/test_architecture_doc.py`) and the two versions
  (`tests/repo/test_versions.py`) as well as the third-party list
  (`tests/repo/test_third_party.py`) and the test tree
  (`tests/repo/test_test_tree.py`). The test tree check holds four rules:
    - No test imports a test or a conftest.
    - Every test file is in `unit` or `scripts` or `repo` or `integration`
      or `e2e`.
    - Every unit test file is named after a module.
    - Every folder of `unit` is a package.
- Support lives in `backend/tests/support` and holds what several test files
  share, imported as `tests.support.NAME`. That is the fake bw and the sample
  vault as well as the test environments and the docs shots.
- The integration tests share the package `backend/tests/integration/support`
  instead. It holds the bw CLI and the dev credentials
  (`tests/integration/support/cli.py`) and the in-process app with the items
  made elsewhere (`tests/integration/support/app.py`). It also holds the
  `Vault` and the comparisons (`tests/integration/support/vault.py`) and the
  restore round trip (`tests/integration/support/restorer.py`). Only the
  fixtures are in `tests/integration/conftest.py`.
- Integration tests (`scripts/integration`) live in
  `backend/tests/integration`. They run the single-user backend against
  Vaultwarden and real bw for what depends on bw's real answers. That means
  the backups and the writes as well as the login.
- End-to-end tests (`scripts/e2e`) live in `backend/tests/e2e` and drive the
  UI with Playwright through the gateway. `tests/e2e/conftest.py` holds the
  fixtures and the package `backend/tests/e2e/support` holds the helpers, one
  module per theme.
- Docs screenshots (`scripts/docs-shots`) come from `backend/tests/e2e/docs`,
  e2e tests that write the images of `docs/images`.

`scripts/ci` also checks the generated files (`scripts/third-party` and
`scripts/mcp-reference`) and the docs. `dev/testing.md` says how to run and
write each kind of test. The dev stack is in `dev/dev-vault.md` and the
commands for one file are in `AGENTS.md`.
