# Testing

The suites, how to run one file of each, how to write a test of each kind,
and what `scripts/ci` checks besides the tests. The dev stack the integration
and e2e tests run on is in [The dev vault](dev-vault.md).

## The suites

| Suite       | Where                                                                                                 | Runs                                                      |
| ----------- | ----------------------------------------------------------------------------------------------------- | --------------------------------------------------------- |
| Unit        | `backend/tests/unit`, mirrored on the packages of `bwtidy`                                            | `scripts/ci`, on the host, with fakes                     |
| Scripts     | `backend/tests/scripts`, the scripts of `scripts/`                                                    | `scripts/ci`                                              |
| Repo        | `backend/tests/repo`, checks on the repo (the architecture doc, the test tree, versions, third-party) | `scripts/ci`                                              |
| Frontend    | `frontend/src`, `*.test.tsx` next to the code                                                         | `scripts/ci`, vitest                                      |
| Integration | `backend/tests/integration`                                                                           | `scripts/integration`, in the app container               |
| End-to-end  | `backend/tests/e2e`                                                                                   | `scripts/e2e`, Playwright on the host                     |
| Docs        | `backend/tests/e2e/docs`                                                                              | `scripts/docs-shots`                                      |
| Demo        | `demo/tests`, the demo's own project                                                                  | `scripts/ci`, with fakes                                  |
| Demo stack  | `demo/tests/stack`                                                                                    | `scripts/demo-stack test`, against the running demo stack |
| Fuzz        | `backend/fuzz`, the pattern engine with Atheris                                                       | `scripts/fuzz`, `fuzz.yml`                                |

## The check tiers

`scripts/ci` defaults to the normal tier. Choose a tier explicitly when you
want the quick or deep checks. All three tiers keep a local
[test history](#test-history).

| Tier   | Command                    | What it runs                                                                                  |
| ------ | -------------------------- | --------------------------------------------------------------------------------------------- |
| Quick  | `scripts/ci --tier quick`  | Only the groups and steps the change touches                                                  |
| Normal | `scripts/ci --tier normal` | Every fast check and the integration and e2e files that cover the change                      |
| Deep   | `scripts/ci --tier deep`   | Every fast check, [the test coverage](#test-coverage), all dev suites and the demo stack test |

Use the quick tier while preparing a branch push. Use the normal tier before a
commit and before a push to main or a tag. Use the deep tier to run every
stack suite in full.

The normal tier has five independent groups. Each group runs its steps in the
order of this table.

| Group    | Steps                                                                                   |
| -------- | --------------------------------------------------------------------------------------- |
| Repo     | Versions, lock files, third-party, markdownlint, docs lint, MCP reference and docs site |
| Backend  | Ruff lint and format, ty and import-linter                                              |
| Pytest   | `tests/unit`, `tests/scripts` and `tests/repo`                                          |
| Demo     | Ruff lint and format, ty and pytest                                                     |
| Frontend | Oxlint, dependency-cruiser, knip, the Vite build and vitest                             |

The groups run side by side after the dependencies are ready. Each group's
output stays together and appears when the group ends. A failed group stops
the other groups.

After the fast checks the normal tier runs the [selected dev
tests](#how-the-normal-tier-scopes-the-dev-tests). Both tiers reset the dev
stacks they use before running any dev tests. The deep tier first measures
[the test coverage](#test-coverage) with `scripts/coverage`. Then it runs
`scripts/integration`, `scripts/e2e` and `scripts/docs-shots` on one pool of
the worktree's dev stacks. When memory and cores allow several stacks, the
e2e suite runs while another stack takes the screenshots and then runs
integration. That stack resets between suites. The demo stack test runs
afterwards on its own stack.

### How the quick tier scopes the checks

The quick tier compares the working tree with the merge base of `HEAD` and
`origin/main`. It includes committed, staged, unstaged and untracked files.
The path mapping follows the test tree and the ownership of each check.

- A `frontend/` change selects the frontend group. A `demo/` change selects
  the demo group.
- A `docs/` change selects docs lint and the docs site build. A Markdown change
  also selects markdownlint in any area. The same docs steps cover
  `overrides/`, `zensical.toml` and `scripts/docs-site`. A change to the
  release notes selects the version check too.
- A change to `docs/restore.md` or `docs/restore.py` also selects backend lint
  and types and the tests of the restore script, and in the normal tier
  `test_backup_import.py`.
- A `backend/` change selects backend lint and types. A source package also
  selects its mirrored directory under `tests/unit`. A flat source module
  selects its mirrored test file when that file exists. Changes under
  `tests/scripts` and `tests/repo` select their own directories.
- A change under `backend/src/bwtidy/mcp` also selects the MCP reference check.
- A Python or npm manifest also selects the version and lock checks. A lock
  file selects the third-party check too.
- A change to `scripts/ci`, `scripts/devlib/` or a workflow selects every
  fast check. An unknown path or a root configuration file does the same.
  A missing merge base with `origin/main` also runs every fast check.

An empty diff runs no check and says so. A dev stack test path selects only
the host checks that cover its file in the quick tier.

`scripts/ci` sizes the workers of pytest and vitest before the fast groups
start. It counts the cores that other processes leave free in a one second
sample, but never fewer than a quarter of all cores. Pytest and vitest each get
half of them while their groups run side by side, and one group alone gets them
all. A busy machine (such as one running another test suite) thus gets fewer
workers, which keeps the frontend tests below their timeout.

Memory can shrink the counts further. A vitest worker needs up to 512 MB and a
pytest worker up to 256 MB, and 1.5 GB stays free for the other groups. When
the available memory (`MemAvailable`) cannot hold that, both groups get the
same smaller share of their counts (at least one worker each). A system without
`/proc` sizes for the cores alone. `scripts/ci` prints the counts it chose
before the groups (`ci: 6 pytest and 6 vitest workers`).

Set `PYTEST_WORKERS` or `VITEST_MAX_WORKERS` to choose a worker count
yourself, which `scripts/ci` honors as it is.

The GitHub workflow has one job per group. On a pull request each of the five
fast groups compares the changed paths and passes immediately when its area is
unchanged. Every job runs in full on a push to main. A selected group runs all
of its checks. The final `ci` job requires every group and checks the release
note.

GitHub also runs the [scanners group](#security-scanners-in-ci) every time.
Like the Debian patch check, it runs outside `scripts/ci`.

Before checking the group results, the final `ci` job checks out the change and
sets up uv. The release note check therefore reports on its own when a group
fails, and it remains skipped outside pull requests.

The docs job caches the Kroki diagrams by a hash of the docs sources. Each
`setup-uv` step uses the uv cache.

The job "debian patches" belongs to no group. It runs `scripts/debian-patches`,
which needs docker, when a Dockerfile or the list of [dependency
patches](patches.md) changed.

### How the normal tier scopes the dev tests

The normal tier compares with the same merge base as the quick tier. The
table in `scripts/devlib/suite_scope.py` names the integration and browser
files that exercise each mapped API module. A mapped frontend area selects
the browser files for its APIs. Other frontend changes select the full e2e
suite.

Changes to the gateway, dev stack or shared test support select both full
suites. Backend changes outside the table also select both. A changed test
file selects itself. A removed test or changes to its suite's fixtures or
helpers select that full suite. Changes to the docs site select its browser
tests. Changes to `compose.yaml`, `compose.vault-only.yaml` or `vault-only/`
select `test_vault_only_compose.py`. Update the table when you add a test
file or change the routes it covers. A repo test checks that the table names
every file in both suites.

The normal tier runs complete test files in the e2e suite's usual order.
When both suites run and enough stacks fit, they use separate stacks at the
same time. With one stack the integration tests run first and the stack resets
before the browser tests. Screenshots are taken by the deep tier or
`scripts/docs-shots`.

### Check timings

The local timings use a 12-core machine. The former full run includes its
first dependency install. The tier runs use dependencies already installed.

| Local run                     | Wall time |
| ----------------------------- | --------- |
| Former full                   | 338.6 s   |
| Former quick                  | 36.7 s    |
| Normal fast checks            | 269.8 s   |
| Quick with no change          | 0.2 s     |
| Quick with one frontend file  | 140.9 s   |
| Quick with one backend module | 51.2 s    |

The former quick check skips the test suites. The frontend quick run now
includes vitest. It runs only the frontend group for a change to
`frontend/src/App.tsx`. Changing `backend/src/bwtidy/writes/path.py` runs
backend lint and types plus the 341 tests in `tests/unit/writes`.

The dev stack suites were timed on a 12-core machine with 16 GB of memory.
Before this change each suite ran on its own, one after another, with its own
reset. Integration used two stacks and e2e three. After it the deep tier ran
them on the three stacks that the free memory allowed. E2e had two stacks.
Docs screenshots and then integration shared the third. The times include
stack preparation:

| Run                                   | Before         | After       |
| ------------------------------------- | -------------- | ----------- |
| Integration                           | 54 min 24 s    | 1 h 13 min  |
| E2e                                   | 48 min 48 s    | 59 min 48 s |
| Docs screenshots                      | 10 min 48 s    | 8 min 44 s  |
| The three suites                      | 1 h 54 min     | 1 h 22 min  |
| Normal tier, one generator API file   | (no dev tests) | 32 min 54 s |
| `dev-vault up`, first build           | 53 s           | 24 s        |
| `dev-vault up` after a backend commit | 6 s            | 12 s        |

The whole deep tier took 1 h 30 min with its fast checks and the 3 min 31 s
demo stack test. The suites side by side only save time when the memory holds
three stacks. With two stacks e2e had one and took 1 h 55 min, so the suites
took as long as before. The scoped normal tier ran 24 integration tests in
56 s and 23 e2e tests in 23 min 19 s, plus the fast checks. The 6 s `up` of
the baseline already had the docs of its commit in the layer cache. Without
the cache a new commit rebuilt the whole docs site. Now a new commit reuses
the docs layer and only stamps the commit into the site.

GitHub workflow wall time is the time from creation to the final update.
The ten runs before the split take 450 / 497 / 411 / 468 / 491 / 461 / 458 /
424 / 431 / 145 seconds from newest to oldest. The nine successes average
454.6 seconds. The 145-second run is cancelled.

## One test file of each suite

One file of each:

```sh
cd backend && uv run --locked pytest tests/unit/queue/test_commit.py
cd backend && uv run --locked pytest tests/scripts/test_docs_lint.py
cd backend && uv run --locked pytest tests/repo/test_test_tree.py
cd frontend && npx vitest run src/App.test.tsx
scripts/integration tests/integration/test_seed.py
scripts/e2e tests/e2e/test_dismiss.py
scripts/docs-shots -k more_menu
cd demo && uv run --locked pytest tests/test_gateway.py
scripts/demo-stack test -k edge
```

`-k NAME` runs one test of any of them. While you change code run only what
fails (a file, `-k NAME`, `-x`, `--lf`), and the whole suite once at the end.

The demo tests that check how a page of the demo looks (reflow and
contrast) load its HTML into Chromium with the helper in
`demo/tests/browser.py`. `scripts/ci` installs the Chromium of the demo's own
Playwright before the demo group runs.

The helpers that several files share go into a support module, never into a
test file: no test imports from another (`tests/repo/test_test_tree.py`).
`backend/tests/support/` is shared by every suite, `backend/tests/e2e/support/`
by the e2e and docs tests.

## Unit, scripts and repo tests

A unit test goes into the file of `backend/tests/unit` named after the
module it covers, in the folder that mirrors its package
(`tests/unit/writes/test_path.py` for `bwtidy/writes/path.py`,
`tests/unit/test_session.py` for `bwtidy/session.py`), a test of a script
into `tests/scripts`, a check on the repo's files into `tests/repo`
(`tests/repo/test_test_tree.py` checks the names). The folders of
`tests/unit` are packages (an empty `__init__.py`), so two of them can hold a
file of the same name. A fixture that the files of one folder share goes into
its `conftest.py`, a helper into a module of `backend/tests/support/`. The
modules of `backend/tests/support/` that help them:

- `fake_bw.py`, an in-memory `bw serve`, and `fake_bw_script.py`, a fake `bw`
  executable, so no unit test runs the real CLI.
- `app_env.py`, the app every unit test builds: `AppEnv(data_dir)` puts the
  fake bw serve with the sample vault, the settings, the app and its
  `TestClient` together, `login()` and `settle()` beside them and the app's
  parts (`queue`, `writes`, `cache`, `db`, `keeper`, `session`, `mcp`) as
  attributes. Its arguments are what tests differ in (another fake vault,
  `extra` items, a clock, the backup `tests/conftest.py` stubs in place of
  the fake one, any setting),
  `with env:` starts it without a login and `env.unlock()` logs in. The
  fixture `env` of `backend/tests/unit/conftest.py` is one logged in.
- `gateway_env.py`, the gateway with fake workers and the helpers of the
  gateway's tests, and `login_env.py`, a fake `bw` executable for the bw
  login and `CliEnv`, the app that runs it, with the helpers of the worker
  mode's tests.
- `sample_vault.py`, items of every type with `SECRETS`, every secret value
  in them, so a test can check none leaks. Each is long and distinctive,
  since a test searches raw files for them and a short value like a four
  digit card code turns up by chance in a timestamp or file stat.
- `mcp_helpers.py`, `queue_helpers.py`, `writes_helpers.py`,
  `sections_helpers.py`, `section_changes.py`, `datatypes_helpers.py`,
  `normalize_data.py` and `ssh_keys.py` for the tests of their theme.
- `quiet.py`, see [Vault values in a failure](#vault-values-in-a-failure).
- `sockets.py`, short directories under `/tmp` for a test's Unix sockets.
  A socket path holds at most 107 bytes and `TMPDIR` can be deep, so no test
  puts a socket under its `tmp_path`.
- `hooks.py`, hooks that do nothing, for a test that builds an object such as
  `VaultCache` or `BwServeProcess` without the app around it.
- `git_repo.py`, a clone with a bare origin and `commit`, for the tests of a
  script that reads git (the pre-push hook's).
- `restore_script.py`, `docs/restore.py` (the restore script of every
  backup) and a fake bw to run it against, for `tests/repo/test_restore_doc.py`
  and `tests/repo/test_restore_doc_without_premium.py`.

The tests of `tests/scripts` load a script by name with the fixture
`load_script` (`load_script("dev-vault")`), and `backend/tests/conftest.py`
puts `scripts/` on the import path so they import `devlib` too.

`TMPDIR` can lie in a git checkout, and git looks for a repository in every
parent of its working directory. So a test that runs git in a `tmp_path`
without a repository sets `GIT_CEILING_DIRECTORIES` to the parent of
`tmp_path` with `monkeypatch`, or git finds the checkout around it. Tools that
read `.gitignore` files look for a repository the same way: markdownlint-cli2
with the repo's `"gitignore": true` skips every file of a `tmp_path` that the
checkout around it ignores. So the markdownlint tests run `git init` in their
`tmp_path` first.

The tests of `scripts/docs-site` (`tests/scripts/test_docs_site_script.py`)
convert a diagram with the real resvg, so they need one of the fonts that
[Releasing](release.md#diagrams) lists, as a docs build does. Without one
they fail with the build's message that no installed font draws the text.
On Debian or Ubuntu `fonts-dejavu-core` is enough, which the CI workflow
installs before `scripts/ci`. Releasing names the packages of other systems.

### Workers and timeouts

`scripts/ci` runs the backend tests of `tests/unit`, `tests/scripts` and
`tests/repo` in parallel with pytest-xdist (`-n WORKERS --dist worksteal`).
The test groups share the free cores and memory as
[The check tiers](#the-check-tiers) describes. A `PYTEST_WORKERS` you set
yourself wins (`PYTEST_WORKERS=4 scripts/ci`). A plain `uv run --locked pytest tests/unit`
runs one test at a time. With xdist a test must not share a fixed port, file,
environment variable or global with another test, use `tmp_path` and
`monkeypatch`. To run one file without xdist when its output or a debugger
matters, pass `-n 0` (or `-p no:xdist` to leave the plugin out):

```sh
cd backend && uv run --locked pytest tests/unit/queue/test_commit.py -n 0
```

One age passphrase pass (scrypt) takes over a second, so in the unit tests
`bwtidy/passphrase.py` is a fast stand-in (the autouse fixture
`scrypt_stand_in` in `backend/tests/conftest.py`, the functions in
`backend/tests/support/passphrase_stand_in.py`): a magic prefix, a hash of
the password and the plaintext, the plaintext. It raises `pyrage.DecryptError`
for a wrong password or damaged bytes like age. A test that needs real age
files carries the marker `real_scrypt` (`pytestmark = pytest.mark.real_scrypt`
for a whole file): one that checks the age format, decrypts with pyrage or the
age CLI, reads a file written by real age, or tests the re-encryption with a
new master password. The integration and e2e tests always use real age.

pytest-testmon is in the dev group for local runs only. `uv run --locked pytest
--testmon` runs only the tests that the changed code reaches (the first run
records which code each test runs in `backend/.testmondata`, later runs pick
from it). `scripts/ci` never uses it, a landing runs every test.

The gateway tests run the app in a `TestClient` context so shutdown stops its
workers even if a test fails. Write fake workers with `gateway_env.write_script`.
It makes each worker stop its process group if the test process dies before
shutdown. The gateway tests wait up to 60 s for a worker to exit.

## Frontend tests

A frontend test is a `*.test.tsx` next to the code it covers, and takes its
render and fetch helpers from `src/test-utils.tsx`.

React Query notifies React on a timer. After `switchAccount` resolves, wait
for the account form with `findByRole` before checking that the previous
account's alerts are gone.

In the merge dialog each Target item option shows the type beside the name.
Whether jsdom puts a space between them in the accessible name depends on how
it computes the display of a flex item. The frontend test accepts either
spacing. The Playwright test checks the exact name in Chromium.

Frontend tests time out at 10 s (`testTimeout` in `frontend/vite.config.ts`),
Testing Library's `findBy` and `waitFor` at 5 s. A test that waits on a poll
or a delay (the auto-commit's 1 s poll, the Bitwarden login's 500 ms, a
debounced check) runs on `vi.useFakeTimers({ shouldAdvanceTime: true })` and
moves the clock with `advanceClock` or `waitForPolls` from
`src/test-utils.tsx` instead of waiting in real time. Both move it outside
`act` and settle in `act` after, because AG Grid waits for each header it
mounts on zero delay timeouts. Inside `act` that wait spins on the fake clock
for a second of real time. `scripts/ci` sizes the vitest workers
for the free cores and memory beside pytest
([The check tiers](#the-check-tiers)). A `VITEST_MAX_WORKERS` you set yourself
wins.

## Test coverage

`scripts/coverage` measures how much of the code the host suites run:

- the backend's `tests/unit`, `tests/scripts` and `tests/repo` over the
  package `bwtidy`, with coverage.py through pytest-cov
- the demo's pytest suite over the package `bwtidy_demo`, with the same tools
- the frontend's vitest suite over `frontend/src`, with V8 through
  `@vitest/coverage-v8` (the section `coverage` of `frontend/vite.config.ts`)

Each part must cover at least 90% of its statements. The script prints the
percentages of statements and branches of each part. Branches are reported
and not enforced. It fails when a part is below the floor or a test fails.
It writes its data and reports to a temporary directory under `TMPDIR`, so
nothing lands in the repo.

The workflow `coverage.yml` runs it on every push to main and every pull
request. It is not a required check. The deep tier of `scripts/ci` runs it
after the fast checks, and the quick and normal tiers leave it out. To measure
locally, run `scripts/coverage`. Name parts to measure only those, as in
`scripts/coverage backend frontend`.

The integration and e2e tests are not measured, since the app then runs in
the dev stack's container. Tracing slows the code, so a test that asserts how
long code takes carries the marker `timing`
(`@pytest.mark.timing`). `scripts/coverage` skips those tests and every other
run keeps them.

## Test history

Every tier of `scripts/ci` records the tests it runs on this machine. That
includes runs from the pre-push hook. The backend, demo and frontend groups use
the suite names `backend`, `demo` and `frontend` respectively.

`scripts/coverage` records the same tests under separate names because tracing
slows them down. Its suites are `backend-coverage`, `demo-coverage` and
`frontend-coverage`.

The stack scripts record their tests too.

| Command | Suite |
| --- | --- |
| `scripts/integration` | `integration` |
| `scripts/integration --root` | `integration-root` |
| `scripts/e2e` | `e2e` |
| `scripts/docs-shots` | `docs` |
| `scripts/demo-stack test` | `demo-stack` |

A script joins the run of the script that started it. A deep check keeps
the fast tests and coverage in the same run as all the stack tests. The
integration scheduler's per-file jobs share one run too.

The `stack` column gives the dev stack number for each integration and
browser test, including the docs screenshots. With several browser workers
`gw0` uses stack 1 and `gw1` uses stack 2. The demo has its own unnumbered
stack.

All checkouts share `$XDG_DATA_HOME/bwtidy/test-history.sqlite`. The data
directory defaults to `~/.local/share`. Set `BWTIDY_TEST_HISTORY_DB` to choose
another database file or `BWTIDY_TEST_HISTORY=0` to turn recording off.
GitHub Actions records nothing. Neither do `uv run pytest` and `npx vitest`
when you run them yourself.

Each worker writes one JSON line per test under
`backend/.test-history/RUN_ID/` in this worktree. The script that started the
run copies the rows to SQLite in one transaction and removes that directory.
After a killed script the next run in this worktree recovers the finished
tests and marks the old run interrupted. A recording error prints a warning
and leaves the exit code alone.

The integration scheduler reads this history to order files by their measured
times, and falls back to the table in the script when there is no history.

The recorder gets the spool path and suite name through the test process
environment. For integration tests `scripts/dev-vault exec --test-history`
asks Compose to forward those variables and the stack number by name.
Their values stay out of the shell command.

The root integration tests write to a private directory under `/tmp` in the
app container. After pytest exits the host user copies the results into the
run's spool and the script removes the private directory. Even a killed root
run leaves no root-owned file in the worktree.

The `runs` table has one row per top-level invocation.

| Columns | Meaning |
| --- | --- |
| `id`, `command`, `tier` | Run ID, command and arguments as a JSON list, check tier for CI |
| `started_at`, `stopped_at`, `duration_s` | UTC times to the millisecond and elapsed seconds from a monotonic clock |
| `result`, `exit_code` | `passed`, `failed` or `interrupted` and the script's exit code. The result is null while running |
| `commit_sha`, `branch`, `dirty` | HEAD, branch (null when detached) and whether the checkout had changes at the start |
| `host`, `cores`, `mem_total_mb`, `mem_available_mb` | Machine name, CPU count and total and available memory at the start |
| `settings` | JSON with the chosen worker and stack counts where applicable |

The `tests` table has one row per test that ran. A test deselected by testmon
has no row.

| Columns | Meaning |
| --- | --- |
| `id`, `run_id`, `suite`, `attempt` | Row ID, link to `runs.id`, suite and occurrence of this test in the suite and run (from 1) |
| `file`, `test_id` | Test file and pytest node ID or the path from `frontend/` and Vitest names joined with a spaced `>` |
| `started_at`, `stopped_at`, `duration_s` | UTC times to the millisecond and seconds spent in test phases or reported by Vitest |
| `setup_s`, `call_s`, `teardown_s` | Seconds per pytest phase, null for Vitest |
| `status`, `skip_reason` | `passed`, `failed`, `error`, `skipped`, `xfailed`, `xpassed`, `timeout` or `interrupted` and the reason for a skip when given |
| `worker`, `stack` | xdist worker and dev stack number when present |
| `fail_info` | Failure output for a failure, fixture error or timeout |

Pytest saves the long report and captured output including stderr and logs.
Vitest saves messages, stacks and diffs. The limit is 64 KiB per test.
Longer reports keep about 32 KiB at each end with a line counting the bytes
cut. The rules in [Vault values in a failure](#vault-values-in-a-failure)
keep secrets out of test output. The dev stacks use a fake vault.

Schema version 2 adds the `unlocks` table. The first run upgrades a version 1
database in place and keeps the earlier runs and tests.

The e2e and docs suites record the unlocks that the e2e profile used to count.
Each row represents one `POST /api/session` start in a stack's `backend.log`
after the last start marker. The marker gives the UTC offset of the gateway
in the app container. The recorder pairs each start with the next answer for
the same account and discards the account name.

| Columns | Meaning |
| --- | --- |
| `id`, `run_id`, `suite`, `stack` | Row ID, link to `runs.id`, suite (`e2e` or `docs`) and dev stack number |
| `started_at`, `stopped_at` | UTC times to the millisecond. Only the stop time is null for an unanswered request |
| `duration_s` | Seconds from start to answer, null when unanswered |
| `status` | HTTP status of the answer, null when unanswered |

To see unlocks per stack in the latest completed e2e run, use `sqlite3`.
The median includes only answered requests.

```sh
db=${BWTIDY_TEST_HISTORY_DB:-${XDG_DATA_HOME:-$HOME/.local/share}/bwtidy/test-history.sqlite}
sqlite3 -header -column "$db" <<'SQL'
WITH latest AS (
  SELECT id FROM runs
  WHERE stopped_at IS NOT NULL AND id IN (
    SELECT run_id FROM tests WHERE suite = 'e2e'
    UNION SELECT run_id FROM unlocks WHERE suite = 'e2e'
  )
  ORDER BY stopped_at DESC LIMIT 1
), ranked AS (
  SELECT stack, duration_s, status,
         row_number() OVER (PARTITION BY stack ORDER BY duration_s NULLS LAST) AS pos,
         count(duration_s) OVER (PARTITION BY stack) AS n
  FROM unlocks
  WHERE run_id = (SELECT id FROM latest) AND suite = 'e2e'
)
SELECT stack, count(*) AS unlocks, count(status) AS answered,
       avg(duration_s) FILTER (WHERE pos IN ((n + 1) / 2, (n + 2) / 2)) AS median_s
FROM ranked
GROUP BY stack
ORDER BY stack
SQL
```

To see the ten slowest tests by median time in the last 90 days, run this
in the same shell. The query averages the middle two times for an even number
of samples.

```sh
sqlite3 -header -column "$db" <<'SQL'
WITH ranked AS (
  SELECT suite, test_id, duration_s,
         row_number() OVER (PARTITION BY suite, test_id ORDER BY duration_s) AS pos,
         count(*) OVER (PARTITION BY suite, test_id) AS n
  FROM tests
  WHERE started_at >= strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now', '-90 days')
)
SELECT suite, test_id, avg(duration_s) AS median_s
FROM ranked
WHERE pos IN ((n + 1) / 2, (n + 2) / 2)
GROUP BY suite, test_id
ORDER BY median_s DESC
LIMIT 10
SQL
```

To read the tests of the last failed run with their failure output, use the
same `db` variable.

```sh
sqlite3 -header "$db" <<'SQL'
SELECT suite, test_id, status, fail_info
FROM tests
WHERE run_id = (
  SELECT id FROM runs WHERE result = 'failed' ORDER BY stopped_at DESC LIMIT 1
)
ORDER BY started_at
SQL
```

## Vault values in a failure

A test that compares a vault value, a password or a console with a text uses
`assert_absent(value, text, what)` or `assert_present(value, text, what)` from
`backend/tests/support/quiet.py`, never a plain `assert value not in text`:
pytest prints both operands of a failed assert, the helpers fail with
"WHAT holds the value" or "WHAT lacks the value". A secret never stands in a
plain `assert`, not in `==`, `in` or a call like `same_secret(a, b)` either:
compare into a bool first and assert the bool, or use `assert_absent` and
`assert_present`. A timeout in a test that reads a console names the time and
`last_prompt(console, prompts)`, a prompt the test knows, never the console.
A test that looks for the sample vault's secrets in the bytes of a database
file uses `assert_not_stored(value, stored, what)`. It finds the value only
where it stands apart, not inside a run of letters and digits: the file holds
ciphertext, fingerprints and file stamps in nanoseconds, and a short value such
as a 4 digit card code turns up in them by chance.
`BwCli.run` and the seeding in `scripts/devlib/seed.py` fail with bw's stderr
only, or with the exit code when stderr is empty.

## Integration tests

```sh
scripts/integration                # backend/tests/integration on three stacks, file by file
scripts/integration --stacks 2     # on two stacks
scripts/integration -k trash       # extra arguments go to pytest, -k runs on one stack
scripts/integration --help         # the usage, starts no stack
```

`scripts/integration tests/integration/test_x.py` runs only that file (a
test path, also with `backend/` in front or as a node id with `::`, replaces
the whole directory), `-k NAME` runs one test. Both run one pytest in the app
container of one stack (`BWTIDY_STACK`, 1 by default), as does a list of files
with `--stacks 1`. One pytest ends with pytest's own summary line (for example
`162 passed in 5183.00s`).

The whole suite runs on several stacks (see
[Several stacks](dev-vault.md#several-stacks)): a scheduler in the script
hands out one file per stack at a time, the longest first. It uses the
measured median of that file's last 10 runs on this machine from the test
history (see [Test history](#test-history)), falls back to `DURATIONS` in the
script for a file with no history, and puts a file with neither last. Keep
`DURATIONS` as that fallback and add a new file to it. It prints how many runs
were ordered by measured history and how many by the table, then runs each as
one `scripts/integration FILE` with the other arguments. The `--root` run of
`test_gateway.py` goes to a stack that has had a plain run, since a root run
as a stack's first one leaves a root-owned venv. `--stacks N` with a list of
the suite's files schedules only those (and the root run when
`test_gateway.py` is among them). On one stack (`--stacks 1`, or a machine
that `default_stacks` gives one) the whole suite is one pytest and then the
root run on the same stack, so the uid isolation is tested there too. Each
run's output goes to `.integration-logs/FILE.log` (`test_gateway-root.log` for
the root run, `integration.log` for the whole suite in one pytest), emptied at
the start of such a run. The script prints a line when a run starts and ends,
then the short traceback of every failed run, a
`FAILED FILE on stack K, log PATH` line each, a `FAILED FILE, no result` line
for every planned run that has none (a run that raised, such as a log that
cannot be opened, is a failed run), and one summary line that adds the counts of
every run, with the wall time of the whole run, in pytest's form (for example
`===== 1 failed, 161 passed, 3 skipped in 1234.56s (0:20:34) =====`).

The script takes a sleep and idle lock (`systemd-inhibit --what=sleep:idle`,
shown as "bwtidy tests" by `systemd-inhibit --list`) by running itself again
under it, so the laptop does not suspend on battery during a long run. If
`systemd-inhibit` is missing or refuses the lock, it prints one line on stderr
and runs without it. The lock does not hold against closing the lid, which
still suspends.

It runs `up` and `setup` first when a stack is not up, and leaves the stacks
running. After an e2e run `scripts/dev-vault reset` (without `BWTIDY_STACK`)
gives every stack a fresh vault. The tests carry the pytest marker
`integration` and skip unless `BWTIDY_DEV_STACK=1` (set in `compose.dev.yaml`
for the app container), so `bw` never runs on the host. The normal tier
selects files by the change and the deep tier runs the whole suite.

### Writing an integration test

A test goes into `backend/tests/integration` and takes the fixtures of its
`conftest.py`: `bw_cli` (the container's CLI, logged in first when it is
logged out or Vaultwarden refuses its login), `bw` (a session of it for a
module) and `app` (the single-user backend for a module, with the auto-commit
of the test stacks). The package `integration/support` holds the helpers
the files share, imported by module (`support.cli`: `BwCli` and the dev
credentials, `support.app`: `App`, `Elsewhere`, `wait_until_listed` and
`without_premium`, `support.vault`: the `Vault`, `support.restorer`). A test
never imports `conftest`.

- A test that writes to the vault undoes every change at the end of the
  module. `test_writes.py` does so with a PUT of the original item, a restore
  from the trash and a permanent delete of a created item, so the suite can
  run again on the same stack. A run that fails midway can leave the vault
  changed: `scripts/dev-vault reset` gives a fresh one.
- A `bw unlock` by the CLI invalidates the session key of a running bw serve
  for the CLI (the app's backups then fail with "Vault is locked"), so a test
  that needs the CLI while the app is logged in runs it with the app's own key
  (`app.session.session_key`) and never unlocks.
- Right after a `POST /sync` that fetched something, `GET /list/object/items`
  answers an empty list for a moment (see `VaultCache`), and bw serve answers
  "Not found" for every object while it decrypts again. A test that reads one
  item made or changed elsewhere (by the CLI, `Elsewhere`) calls
  `wait_until_listed(app, item_id)` from `support.app` (`tests/integration/support/app.py`)
  first: it syncs and waits until bw serve lists the item. A sync followed by
  `cache.load` needs no such wait.
- Vaultwarden gives every account premium and a running bw serve keeps the
  premium flags it has read. A test of an account without premium runs inside
  `with without_premium(app):` from `support.app`. It ends the session and
  starts bw serve again on CLI state without premium. After the new login it
  checks that bw serve no longer takes `archived=true` (`archive_listed`).
  The end of the block brings premium back the same way. Each side is a new
  login, so a session key taken before the block is stale (`Elsewhere` reads
  the current one).

`test_gateway.py` starts the real gateway on a free port and logs two
accounts in through it, each worker as its own uid.
Its tests run twice, with the usage stats off and on (`stats-off` and
`stats-on` in their ids). That needs root in the container, so the test skips in
a plain run:

```sh
scripts/integration --root tests/integration/test_gateway.py
```

`--root` runs pytest as uid 0 (`scripts/dev-vault exec --root ...` does the
same for any command) with `uv run --locked --no-sync --no-cache`, so uv never
touches the container's venv or uv's cache, which belong to uid 1000, and
without bytecode or the pytest cache, so nothing root-owned is left in the
mounted worktree. It
imports bwtidy from the readable copy that the gateway of the dev stack uses
(see The gateway in the dev stack in dev/dev-vault.md). So its workers start
also from a worktree checked out with umask 077. A plain
`scripts/integration` creates that venv as uid 1000. On a stack without it
`--root` refuses to run and says to run a plain `scripts/integration` first.
A root run there would leave the venv and uv's cache root-owned, and every
later plain run of the stack would fail. The test makes
the account directories under `/tmp` in the container (the workers' uids can
enter them) and deletes them at the end. Root in
the container has no `CAP_SYS_PTRACE`, so the test finds a worker through
its bw serve's command line, never through `/proc/PID/environ`.

`test_bw_login.py` logs the CLI out through `POST /api/bw-logout` and in
again through the web login routes. Whatever happens, it logs the CLI in again
at the end.

Every pytest run starts from a logged in CLI, whatever ran before on the stack
(the `bw_cli` fixture). The fixture unlocks the CLI and syncs. When the CLI is
logged out or Vaultwarden refuses its login, it logs in again. A master
password change revokes the login while `bw status` still says locked. This
happens in `test_reencrypt.py` and in an e2e run on the same stack.

## End-to-end tests

```sh
scripts/e2e                       # reset three dev stacks, run backend/tests/e2e on them
scripts/e2e --no-reset -k logout  # keep the vault, extra arguments go to pytest
scripts/e2e --stacks 2 -vv        # on two stacks, -vv shows each test's xdist worker
scripts/e2e --help                # the usage, starts no stack
```

`scripts/e2e tests/e2e/test_x.py` runs only that file (a test path, also
with `backend/` in front or as a node id with `::`, replaces the whole
directory), `-k NAME` runs one test. Both run on one stack (`BWTIDY_STACK`, 1
by default), which saves the reset of the others.

`scripts/e2e` runs `reset` of each stack (or with `--no-reset` only `up`, and
`setup` when the stack was not up), starts a gateway as root in each stack's
app container (see
[The gateway in the dev stack](dev-vault.md#the-gateway-in-the-dev-stack)),
waits for `/api/health` and runs pytest on the host with
`BWTIDY_E2E_URL=http://127.0.0.1:<BWTIDY_APP_PORT>` (one stack) or
`BWTIDY_E2E_URLS` (several). Playwright's chromium opens that URL, `bw` never
runs on the host. Afterwards it stops every gateway with SIGTERM (a clean stop
of every worker, which ends its session and commits pending edits), also after
a failure or Ctrl+C, and leaves the stacks up. It exits with pytest's code and
ends with pytest's summary line. Like `scripts/integration` it holds a sleep
and idle lock for the run (closing the lid still suspends). A killed run
leaves the gateways running, stop them as
[The gateway in the dev stack](dev-vault.md#the-gateway-in-the-dev-stack)
says.

Chromium cancels every download when `TMPDIR` holds a `..` component. So
`scripts/e2e` gives pytest the canonical path of the same directory in
`TMPDIR` and leaves an unset `TMPDIR` unset. `scripts/docs-shots` runs the
tests through `scripts/e2e` and gets the same.

Every test opens its account through the account form. A worker starts again
at the unlock after every log out. Use `--no-reset` when the tests before
leave the vault as it was. Use `--prepared` when the stack is already up and
reset. This skips the image build and setup.

The whole suite runs on several stacks (see
[Several stacks](dev-vault.md#several-stacks)) with pytest-xdist,
`-n N --dist loadfile --no-loadscope-reorder`: every file runs on one worker,
in its order, and worker `gwK` drives stack K+1. Each worker takes the next
file in the order of one stack (alphabetical), so the files of a stack run in
the same order as on one stack. `scripts/e2e` passes the stacks' URLs in
`BWTIDY_E2E_URLS` (comma separated), and `conftest.py` (`pick_stack`) sets
`BWTIDY_E2E_URL` and `BWTIDY_STACK` of its worker at import, so the tests'
own `scripts/dev-vault exec` calls reach the same stack. `--stacks N` sets the
number, also for a list of files. A crashed worker is not replaced
(`--max-worker-restart 0`), a new one would have no stack.

The gateway's output of the run is appended to `.dev-vault/backend.log`
(`.dev-vault-K/backend.log` for stack K), after a line with the start time, so
a failure can be read afterwards. With `-vv` (`-v` only cancels the `-q` of
`addopts`) pytest names each test's worker (`[gw1]`), so its stack (2). The
workers' output is in each account's `worker.log`. Every line of both starts
with its time in UTC, only what `bw serve` itself prints to stderr has none.
To place a frozen login, read `POST /api/session for ACCOUNT starts` and
`answered STATUS` in the gateway's log and the `Login: STEP` lines in
`worker.log`: the step after the last line is the one that hangs.

`test_vault_only_compose.py` drives no grid. It runs in this suite because
it starts containers on the host. It builds the image's target `app` from the
worktree and starts `compose.yaml` with `compose.vault-only.yaml` in a
compose project of its own. The stack's Vaultwarden is the only vault host.
It logs the dev account in through that bwtidy and checks that no other host
is reachable from its container. It removes the project and the image at the
end.

### Writing an e2e test

Every test in `backend/tests/e2e` carries the pytest marker `e2e` and skips
unless `BWTIDY_E2E_URL` is set. The normal tier selects files by the change
and the deep tier runs the whole suite. The tests reach the app through the
gateway. Every fresh browser context starts at the account form. The first
test after a reset creates the dev account through it with `enter_account`.
The helper also runs the Bitwarden login when `unlocked_page` needs it.
`test_accounts.py` deletes the restore account's directory at its
start, so it can create that account anew. `test_delete_data.py` deletes the
restore account through Delete my account (never the dev account), and runs
Delete my data on the dev account, which empties its change log and its
backups.

To add a test, write a `test_*.py` in that directory and take what it needs
from the fixtures in `conftest.py` and the helpers in
`backend/tests/e2e/support`:

- `base_url`, the app's URL. `page.goto("/")` works, the context has it as
  its base URL.
- `page`, a page in a fresh browser context per test (no cookie, no
  `localStorage` from another test, so it starts at the account form), and
  `unlocked_page`, the same page with the dev account open, unlocked with
  the dev master password and showing the grid (it creates the account and
  logs in through the web login when the account is new or its CLI is
  logged out).
- `api`, the API with the page's cookies: `api.get("/api/queue?status=pending")`
  answers the parsed JSON and fails on a status that is not 2xx.
  `api.wait_saved()` waits until no UI edit is pending and no commit runs.
- `mcp_call`, a tool call over streamable HTTP at `/mcp` that answers the
  tool's text: `mcp_call("list_items", folder="Work")`. It carries the token
  of `mcp_token`, which makes a new MCP token in the unlocked page's app bar
  (MCP token, Create or Replace) and reads it from the dialog, so the token
  of an earlier test stops working (the gateway finds the account by the
  token). `create_mcp_token(page)` and `mcp_caller(base_url, token)` (both
  in `support.mcp`) do the same for a test that needs its own.
  MCP is disabled after every login, a test enables it with the switch in
  the app bar (click it, then wait until it is checked, it follows the
  server's answer). The switch refuses without a token that has not
  expired, so a test makes one first (`mcp_call` and `mcp_token` do).
- `fixture_items`, the items of the three fixture files by name, and
  `assert_no_secrets(text)`, which fails when the text holds one of their
  secret values (values under 6 characters are left out, they turn up by
  chance), naming the item and the column, never the value.
- `file_put_back` and `vault_put_back` put the vault back at the end of a file
  or of each test (`put_back` in `support.elsewhere`): one restore of every
  item the change log rows since the start wrote, from the oldest row's
  backup, then as another device the permanent delete of what that leaves in
  the trash (the items the writes made, an item a move or a convert replaced)
  and of the folders no item is in. A file takes the first with
  `pytestmark = pytest.mark.usefixtures("file_put_back")`, which also ends the
  session at the end of the file, so the next unlock loads what was put back
  as another device. `put_back` fails when the oldest row's backup is gone
  (`test_backups.py` deletes one and puts its items back itself).
- The test stacks commit after 10 s, not the product's 180 s: the session
  fixture `quick_auto_commit` puts `TEST_AUTO_COMMIT` (10 s, 20 changes) for
  the dev account before the first test of a stack, and the account keeps it
  until the next reset. A test that changes the auto-commit puts back what it
  found. The integration tests' `app` fixture (and `test_mcp.py`'s server)
  set the same for their app.

The plain helpers to import, one module of `support` for each theme:

- `support.login`, the login and account flows: `enter_account(page, email)`
  (opens `/` and goes through the account form unless the browser remembers
  the account, creating it when it is new), `open_account` (fills the form and
  continues), `log_in` (unlocks, or runs the web login when the account's CLI
  is logged out), `unlock`, `web_login`, `web_login_done`, `log_out` (the
  Bitwarden box unchecked), `log_out_of_bitwarden` (checked, waits for the
  Bitwarden login form), `log_out_dialog` (opens the dialog and sets the box)
  and the dev credentials.
- `support.pages`, the grid and dialog helpers: `grid`,
  `cell(page, item, column)` (searches for the item and answers its cell),
  `item_cell(page, item_id, column)` (the cell by item id, the search box
  untouched), `row(page, item_id)`, `search` (types into the search box and
  waits for the rows), `settle` (waits for the rows after a filter or a sort),
  `type_into` (an inline edit with Enter), `editor` (any open cell editor or
  dialog), `pick(scope, combobox, option)` (picks in a MUI select),
  `hover_tooltip`, `shown_tooltip` and `point_at` (see the gotchas), `MASK`
  and `QUEUED` (the class of a cell with a queued value).
- `support.api`, `Api` and the queue helpers: `rows_by_name(api)` answers the
  grid's rows (secrets masked) and `secret_is(api, row, column, value)`
  compares a secret cell without showing it. `last_entry_id(api)` before a UI
  edit and `commit_new_entries(api, after)` after it commit the edit at once
  instead of waiting for the auto-commit, and fail when it is not applied.
  `discard_entries(api, ids)` dismisses failed entries and rejects pending
  ones among those ids.
- `support.elsewhere`, the bw helpers of another device:
  `elsewhere(script, *args)` runs a shell script with `bw` as another device
  (a second CLI state in the app container, see
  [Trying the auto-commit](dev-vault.md#trying-the-auto-commit)),
  `trashed_ids()` answers the ids in the trash that way,
  `edit_notes_elsewhere(item_id, notes)` changes an item's notes and
  `put_notes_back_elsewhere(item_id, notes)` puts them back.
- `support.vault_items` makes and removes items and templates through the app
  (`new_item_dialog`, `trash`, `save_templates`, `wait_templates_saved`,
  `NAME`, `GENERATED_LENGTH`).
- `support.queue_page`, the MCP switch and the queue page (`mcp_switch`,
  `enable_mcp`, `item_id`, `open_queue`, `select`, `approve_result`,
  `APPROVE_TIMEOUT`).

Tests may write to the vault, but every file leaves it as it found it: the
files of a stack run one after the other on the same vault, and which file
follows which depends on the split over the stacks. A file that writes
through the app uses `file_put_back` (or `vault_put_back` when its tests need
the seeded items each time), and a test that changes an item as another device
puts it back itself, also as another device. What a put back cannot undo: an
item moved into an organization comes back as a new item with the same
content (a new id), the password history and the revision dates show the put
back, and the tool note keeps a section a test saved and emptied again (an
empty list, or the generator's built-in default stored where none was).
Within a file a test must not depend on what another test wrote: pick items
no other test touches.

A test that makes a save or proposal fail dismisses its own failed entries
in teardown, even when an assertion fails. Keep the entry ids so the cleanup
leaves other entries alone. Reject an edit or proposal still pending if the
test stopped before the commit or approval.

Restoring the items does not clear the queue. Each fresh browser context
reports a failed UI edit again and its alert can cover controls on any page.
See `conflicting_edit` in `test_auto_commit.py`.

`test_dismiss.py` makes a grid edit fail with a conflict: it changes the
item through the second CLI state of
[Trying the auto-commit](dev-vault.md#trying-the-auto-commit)
(`bw_elsewhere`) before it presses Commit now, with the auto-commit set to
wait an hour meanwhile (and set back at the end). Then one test dismisses
the failed entry and one retries it over the change elsewhere.

### Accessibility tests

`test_accessibility.py` checks the web UI for a screen reader and a keyboard
(docs/reference/ui.md, Keyboard):

```sh
scripts/e2e tests/e2e/test_accessibility.py              # the whole file on one stack
scripts/e2e tests/e2e/test_accessibility.py -k pass_axe  # only the axe tests
```

- The axe tests open every page, menu and dialog that docs/reference/ui.md
  names and run axe-core on each, in the light and the dark color mode
  (`Axes.scan`, which emulates the color scheme and waits until the theme and
  the animations have settled). They check the rules of WCAG 2.2 A and AA and
  axe's best practices, and fail with every violation they found, each named by
  view, mode, rule and element. `KEPT` lists the few violations bwtidy keeps,
  each with its rule, the selector of its element and why.
- The keyboard tests press keys only (`tab_to`, `press`, `arrow_to_column`)
  and check after each one that the element with the focus shows a ring
  (`expect_focus_ring`): log in, find and edit a cell, reveal and hide a
  secret through the cell menu, the header menu, approve and reject proposals
  on the Queue, restore from the Change log, and that a menu or dialog takes
  the focus and gives it back on Escape.
- In both modes the non-text contrast test measures the focus indicators on
  More actions, Settings in its menu, Search and a grid cell. It also checks
  the idle Search border and an unchecked merge box in Columns. Each must
  reach 3:1 against its background.
- The focus test tabs through the Vault without the demo banner. It checks
  that the app bar, grid headers and pinned columns never cover the whole
  focused control. It also moves from the header into the first row.

`test_docs_accessibility.py` runs the same axe rules on the docs home, one
page per navigation section, search results and a missing page. The demo's
`tests/test_accessibility.py` checks the start page with usage data and the
banner over a stand-in for the app. Both run in light and dark modes. The
demo checks the server's HTML without loading the chart scripts.

axe-core comes from axe-playwright-python, a test dependency of both projects
(MPL-2.0, like axe-core it bundles). Nothing of it ships, so
`scripts/third-party` does not list it. A new view or dialog gets its scan in
the test of its page. A new violation is fixed, or kept in `KEPT` for its
element alone with the reason above it.

The frontend tests of the same fixes sit next to their components: the names
and live regions (`WriteAnnouncer.test.tsx`, `QueueButton.test.tsx`,
`Masked.test.tsx`), what a focused cell says (`cellDescription.test.ts`), the
cell and header menus from the keyboard (`GridPage.test.tsx`) and the focus
ring (`colorMode.test.tsx`).

### Playwright gotchas

- The account and Bitwarden login forms both have Server and Email fields.
  Scope a Bitwarden login locator to `web_login_form`, which finds the form by
  its Log in button. Locate Server as a textbox, since `get_by_label` can also
  resolve to its label while the form appears.
- The Queue button's label is `Queue, N unsaved edits`, `Queue, N MCP
  proposals to review` or with both `Queue, N pending: ...` (N their sum), and
  it polls every 10 seconds, so wait at least 12 seconds for an MCP proposal
  to show.
- On the Queue page each entry's checkbox has the entry's summary as its
  accessible name.
- A role's `name` matches a substring unless `exact=True`. A Change log row
  that a later restore undid also holds a button named `Restored DATE: ...`,
  so look its Restore button up with `name="Restore", exact=True`.
- Approve all runs in the background: read the tabs after the Working spinner
  is gone and the pending list is empty.
- AG Grid fades a row out after the rows change, and a row shown again can be
  in the DOM twice for about 300 ms (the leaving one has `ag-opacity-zero`).
  `item_cell` skips fading rows and `search` waits.
- A click on a cell focuses it, and AG Grid keeps the row of the focused cell
  rendered when it scrolls out of view.
- For a moment after Hide empty columns the grid's scroll area keeps the width
  of every column, so a hover that scrolls then can go past the real end and
  the grid pulls the headers back under the pointer, onto another column.
  `show_columns_of` in `test_normalize.py` waits until it has settled.
- A failure message must not show a secret: compare a revealed value as a
  bool, never with `expect`, and never assert on a dict that holds an item.
- AG Grid keeps a fading cell tooltip in the page with the class
  `ag-tooltip-hiding` until its animation ends, so read `shown_tooltip(page)`,
  never every `.ag-tooltip`. `hover_tooltip(page, target)` points the mouse at
  a cell or header and answers `shown_tooltip(page)`.
- Every reload of the rows (after a commit, also the auto-commit of the
  `Update the to-fill list` entry a commit queues, about 10 s later on the
  test stacks) refreshes the cells, and AG Grid hides a shown tooltip then and
  shows it again only at the next mouseenter. So `hover_tooltip` points again
  when no tooltip shows within 3 s, as a person moves the mouse off and back
  on.
- `point_at(page, target)` moves the mouse off the grid first (so the target
  gets a mouseenter of its own), scrolls a target out of view to the middle of
  the grid, leaves one in view where it is, and moves the mouse to its centre
  once it has held still for 300 ms. Playwright's `hover()` scrolls a pinned
  cell sideways and waits only two animation frames for the target to hold
  still, while the rows may still slide after a filter.

## Documentation screenshots

```sh
scripts/docs-shots                # take every screenshot again, delete the images no test wrote after a pass
scripts/docs-shots -k more_menu   # take only the shots of the tests named, delete nothing
```

The screenshots in the docs come from the docs tests in
`backend/tests/e2e/docs`: Playwright tests like the e2e tests, with the same
fixtures (`unlocked_page`, `api` and the rest) and helpers (`cell` and the
rest, `from support.pages import ...` as in the e2e tests), driving the app
against the seeded dev vault in a 1600 by 900 viewport. `scripts/docs-shots`
runs them through `scripts/e2e tests/e2e/docs` with `BWTIDY_DOCS_SHOTS=1`, so
on one stack and after its reset. With `--prepared` it uses the selected
stack that is already up and reset. Without `BWTIDY_DOCS_SHOTS=1` the folder's
`conftest.py` skips every test. A whole `scripts/e2e` run writes no image.
The folder's `conftest.py` adds to the e2e one. Pytest puts
`backend/tests/e2e` on the import path so it finds the `support` package.

A test calls `shot(page, NAME, frame=..., around=[...], margin=...,
highlight=[...])` from `backend/tests/support/docs_shots.py` (import it with
`from tests.support.docs_shots import shot`) for each image, before a click,
with a menu open, in the dialog it opens. It writes `NAME.png` into the
staging directory that `scripts/docs-shots` names in `BWTIDY_DOCS_SHOTS_DIR`
(a hidden folder inside `docs/images`), or into `docs/images` (`IMAGES`, the
one folder of every documentation image) when the variable is not set. It does
nothing outside a docs run, so an e2e test may call it too. The script moves
the images of the staging directory over `docs/images` only when the run
passed, and removes the staging directory in every case, so a failed run
leaves `docs/images` as it was.

- Frames: `window` (the default) is the whole viewport. `band` is the full
  width, cut above and below to the elements in `around` plus the margin,
  which is one number or `(top, bottom)`. `box` is the elements in `around`
  plus the margin on every side. The margin is 16 px by default, the
  rectangle is clamped to the viewport, and an element in `around` (or a
  highlight) outside the viewport or hidden fails the test with its selector.
- Highlights: each entry of `highlight` is a locator or `(locator, label)`.
  It gets a 3 px magenta outline a little outside the element, and a label
  such as `"1"` in a small badge on its top left corner. They are elements
  drawn above the page for the shot and removed right after it, also when it
  fails, so the next step and the next shot see the page as it was.
- The shot waits until the page's animations are over (a menu or popover
  grows in, measured sooner its box is too small), runs with animations off
  and the caret hidden, and hides every element with `data-shot-hide` (the
  faint build commit after the title in the app bar and the Version line of
  the About page, which change with every commit). A hidden element keeps its
  room, but in the app bar it takes none, so the build commit's width does not
  move the buttons after it.
- The shot also scrolls every switch back to its start. A click that
  Playwright retries (its target covered, say by a menu that is still
  closing) scrolls the target into view with a forced alignment. A switch's
  input is three times as wide as the switch and its root hides the
  overflow, so the root scrolls and the track and thumb sit to the left,
  clipped. A user cannot scroll that box. `test_docs_shot_switches.py` in
  the e2e suite shows it on the grid's toolbar.
- The docs tests' Chromium runs with `--disable-partial-raster` (their
  `conftest.py`): a partial raster draws the grid's rounded corners a few
  pixels differently from run to run. A shot of the whole grid calls
  `wait_for_grid(page)` first: the grid lays out its horizontal scrollbar a
  moment after its rows show.
- Names are lowercase letters, digits and hyphens, flat and unique across
  the repo: a name taken twice in one run fails with both tests. So a doc can
  move or split and an image can be used by several docs without a new name.
  Nothing depends on which markdown file links which image.

A docs test that writes to the vault puts it back at its end (`put_back`), so
the tests after it see the seeded vault. The tutorials are the exception: a
reader takes them in order, so `test_tutorials.py` holds one test for each,
in the order of the docs, each continuing from the vault the one before left.
Its module-scoped fixture `one_vault` puts the vault back once, after the
last, and a tutorial whose predecessor did not pass in the run skips
(`-k test_tutorials` runs them all). Before the first tutorial the fixture
deletes the dev account and makes it again (`dev_account_anew` in
`support/accounts.py`). The tutorials then start from the empty Queue and
Change log of a reader's new account, whatever docs tests left there before,
so `-k test_tutorials` takes the same images as the full run. Each tutorial
test carries the marker `tutorial` with its page, and
`tests/repo/test_tutorial_order.py` checks that their order is the one of
the docs' nav and that only that fixture puts the vault back. Times, backup
names and backup sizes differ from run to run, and a hidden cell
(`data-shot-hide`) keeps its width, so the table still sizes its column by
the real text. The Change log shots in `test_tutorials.py` and
`test_explanation.py` use `page.route` with `FixedValues` in `docs_shots.py`
to replace those values and keep the times in order.

The grid loads pending edits into the same cache as the Queue page. Your
first cleanup routes pending requests through `fixed_queue` before the first
edit. Each edit gets its time in queue order even if both arrive in the same
second. The test waits for both lines to show their fixed times in order
before it takes the Queue screenshot.

The full run deletes every image in `docs/images` first, so an image no test
takes any more is gone. A run of some tests (`-k NAME` or a test path)
deletes nothing and rewrites only their images. Both then run
`scripts/docs-lint`, so a new image no doc links yet, or a link to an image
no test takes any more, fails the run. Two runs on the same code give the same
files on one machine, byte for byte, but another machine's fonts give other
files. A UI change reruns the docs tests of what it touches
(`scripts/docs-shots -k NAME`) and commits the changed images with it. The
[pre-push hook](#the-pre-push-hook) makes sure of it: a push that touches the
UI takes every screenshot again and commits those that changed.

## The pre-push hook

```sh
scripts/install-hooks           # once after cloning, --force replaces a pre-push hook that is not ours
```

`scripts/install-hooks` links `hooks/pre-push` of the repo's git directory
(`git rev-parse --git-common-dir`, which every worktree shares) to the
committed `scripts/hooks/pre-push`, in the main checkout when it has that
file. Running it again changes nothing. It keeps a pre-push hook that is not
its own and prints it, and it never changes git's config: with
`core.hooksPath` set git runs the hooks there instead, which it says. The hook
runs `scripts/pre-push` of the checkout you push from, so the checks are those
of the code you push. Its decisions are in `scripts/devlib/prepush.py`.

On every push it reads the refs git pushes. A delete, a tag on a commit the
remote has and a branch on such a commit check nothing, so a push without a
new commit runs nothing. Otherwise, in two steps that each say what they do:

1. `scripts/ci --tier normal` on the commit of each ref pushed to `main` or a
   tag. A push to another branch runs `scripts/ci --tier quick`, scoped to the
   change. When that commit is the checked-out HEAD and the checkout has no
   changes nor untracked files, ci
   runs in place. Otherwise it runs in a temporary worktree of the commit
   (`git worktree add --detach`, removed after), where ci first installs the
   dependencies. Either way it tests what is pushed. A failure stops the push.
2. When the push changes a file under `frontend/src/` or
   `backend/tests/e2e/docs/` (against the remote's commit, or for a new
   branch against its merge base with the remote's `main`),
   `scripts/docs-shots` takes every screenshot again, about 3 minutes when the
   dev stack's snapshot exists (the dev stack stays up, `scripts/dev-vault down`
   stops it). That needs the pushed commit checked out without changes, else
   the push stops and says so. When `docs/images` changed, the hook commits
   exactly those files as "Take the docs screenshots again" and stops the push.
   Push again: the screenshots are then current.

A step that passed on a tree (the same files, whatever the commit) is noted in
`bwtidy-pre-push` in the git directory and skipped when that tree is pushed
again, so the push after the screenshots commit runs only `scripts/ci`. The
normal tier is noted as `ci-normal` and skips both tiers. The quick tier is
recorded against the base tree and skips only the same quick check. A tree
that passed only the quick tier runs the normal tier on a push to `main`.

## Checks on the repo

Besides lint, types, the build and the tests, `scripts/ci` runs these.

### Dependencies

Dependencies change only through the lock files, and every script installs
from them locked (AGENTS.md, Checks): `uv sync --locked` and `uv run --locked`
fail on a `backend/uv.lock` or `demo/uv.lock` that is out of date, `npm ci` on a
`package-lock.json` that does not match its `package.json`. `scripts/ci` runs
`npm ci` in a fresh worktree and again when `frontend/package-lock.json`
changed since the last install (it stamps
`frontend/node_modules/.bwtidy-lock-sha256` with the lock file's sha256), and
does the same in `tools/markdownlint/` for its markdownlint check
(`scripts/devlib/markdownlint.py`). Its check `lock files`
(`scripts/devlib/locks.py`) compares each npm lock file (`frontend/`,
`docker/bitwarden-cli/`, `tools/markdownlint/`) with its `package.json` every
time.

The demo's project installs bwtidy from `../backend` as an editable package
(`demo/pyproject.toml`), so the demo tests import the backend source of the
checkout. A backend edit reaches them on the next run without a new install,
also when the version stays the same. A plain path dependency would keep its
first copy of the package until the version changes.
`tests/repo/test_demo_backend_source.py` checks this with a backend edit
between two locked syncs. The demo image takes bwtidy from the normal image it
builds on (`demo/Dockerfile`) and never installs it from `../backend`.

Each dependency is declared with a compatible range in npm's caret sense
(AGENTS.md, Checks), which `tests/repo/test_dependency_ranges.py` checks for
`backend/pyproject.toml`. `scripts/update-deps` updates everything within the
ranges: `uv lock --upgrade` in `backend/` then `scripts/demo-lock`, `npm update`
and `npm ci` in `frontend/`, `npm update --package-lock-only` in
`docker/bitwarden-cli/` (only the image installs the CLI) and in
`tools/markdownlint/` (`scripts/ci` installs it again once its lock file
changed), the tag and the commit in
`docker/bitwarden-cli/source.json` (`git ls-remote` of the tag `cli-vVERSION`
for the version `package.json` pins, an error when Bitwarden has no such tag)
and the version in the docs that state it, the digest of each image that the
`Dockerfile`, `demo/Dockerfile`, `demo/edge/Dockerfile` and `compose.demo.yaml`
name, also the default of an `ARG` there (its tag stays), and
the commit SHA of each action to the newest release tag of its major version.
Then it runs `scripts/third-party` and the version check, prints what changed
per ecosystem and lists the updates beyond the ranges (new majors, newer image
tags) without applying them. `scripts/update-deps --dry-run` shows the same and
writes nothing. It never commits and never changes the version of bwtidy, review
and commit what it changed as any other change.

The CLI's version is an exact pin, so a new one is a change by hand or a
Dependabot pull request. Bump it in `docker/bitwarden-cli/package.json`, run
`npm install` there and then `scripts/update-deps --cli-pin`. It writes the
tag and its commit in `source.json` and the version in the docs that state it
(`CLI_PIN_DOCS` in the script), and `--root DIR` writes them in another
checkout. A line that tells what one version of bw did stays as it is.
`tests/repo/test_bitwarden_cli_source.py` fails while the tag is not `cli-v`
plus that version or a doc states another one. Dependabot's pull request gets
that commit by itself and can be merged once ci passes on it
([Releasing](release.md#the-cli-pin-of-dependabots-pull-requests)).
`tests/integration/test_bw_cli_build.py` checks the image: its bw is that
version, its build bundles no module under `bitwarden_license/` and its
`SOURCE` file names the pinned commit. It also checks that `SOURCE` names the
commit of the bundled SDK and that every WebAssembly file of the build is the
SDK's.

A dependency that something else holds back at a version with a security flaw
is patched: by an `overrides` entry of a `package.json`, an `--only-upgrade` in
a Dockerfile or a setting of uv. [Dependency patches](patches.md) lists every
patch with why it is there and when it can go, and says which checks read the
list. `--cli-pin` and the workflow of Dependabot's pull requests change only
the CLI's version, so they keep its overrides.

After a change to the dependencies (`npm install` in `frontend/`, `uv add` or
`uv lock` in `backend/`), run `scripts/demo-lock` and `scripts/third-party`.
Commit the `demo/uv.lock` and `frontend/src/about/thirdParty.json` they write.
The demo image installs the demo's locked packages into the backend's venv, so
`tests/repo/test_demo_lock.py` fails while a version differs from
`backend/uv.lock`. The About page lists every package from
`thirdParty.json`, and `scripts/ci` fails while it differs from the lock files.
A package whose metadata names no license makes it stop with the package's
name. Look the license up in the package's own repository and add it to
`OVERRIDES` in the script, with where you checked it.

A package whose files are committed as they are instead (IBM Plex Mono, the
docs site's code font in `docs/assets/fonts/ibm-plex-mono/`) has its entry in
`BUNDLED` of the script. `tests/repo/test_third_party.py` checks that the list
holds it and that its folder holds the two woff2 files and `LICENSE.txt`.

### Docs lint

`scripts/docs-lint` (stdlib only, run by `scripts/ci` after the third-party
check) reads every markdown file of the repo
(`git ls-files -co --exclude-standard`) and checks that each local image link
(`![alt](path)`, `![alt][ref]`, an `img` tag's `src`, outside code) points to a
file, and that every file in `docs/images/` is linked from some markdown file,
whichever one. Every picture, also one that points to a URL, needs a non-empty
alt text (an `img` tag needs a non-empty `alt` attribute). It also checks that
each other local link (`[text](path)`, reference style, an `a` tag's `href`)
points to a file, and that a `#anchor` on a link to a markdown file (or a bare
`#anchor`) matches a heading of that file by GitHub's slug rules. Finally it
applies the prose style rule of `AGENTS.md`: a semicolon, an em dash or ` -- `
as a dash outside code, HTML comments and link targets is a problem (an HTML
entity such as `&amp;` is not). A diagram (a fenced code block of a Kroki type,
see [Releasing](release.md#diagrams)) without `alt="TEXT"` after its type is
a problem too. It prints one line per problem and exits 1, nothing
and 0 when all is well.

### Frontend linters

The frontend's linters run in `frontend/` as `scripts/ci` runs them:

```sh
npm run lint            # oxlint, with the import rules and consistent type imports
npm run lint:deps       # dependency-cruiser: what imports what, no cycles (.dependency-cruiser.cjs)
npm run lint:exports    # knip: no file, export or type that nothing uses (knip.json)
```

### The MCP reference

`scripts/mcp-reference` (run by `scripts/ci` with `--check` after the docs
lint) writes `docs/reference/mcp-tools.md` from the tools the MCP server
registers, so after a change to a tool run it and commit the page. It imports
bwtidy, so it starts itself again through `uv run --locked` in the backend venv
when needed. Its intro is in the script (`INTRO`). A tool's description is short
paragraphs and lists split by blank lines (`paragraphs` and `bullets` in
`backend/src/bwtidy/mcp/texts.py`), which the page keeps, its `code` spans as
code, and its parameters follow in a table.

`scripts/ci` then builds the documentation site strictly, see
[Releasing](release.md#the-documentation-site).

## Fuzzing

`backend/fuzz/fuzz_patterns.py` fuzzes the pattern engine
(`backend/src/bwtidy/patterns`) with [Atheris](https://github.com/google/atheris),
a coverage guided fuzzer built on libFuzzer. The engine reads untrusted
patterns and values, so the target checks the promises of the package
docstring for every input:

- `compile_pattern` raises nothing but a `PatternError`.
- `score` raises nothing but a `ValueTooLong`, and that only for a value
  longer than `LIMITS.max_value_len` after NFC normalization.
- The distance is 0 or more and the score lies between 0 and 1.
- The score is 1 exactly when the distance is 0, and `first_edit` and
  `expected` are None exactly then.
- `first_edit` lies within the NFC value.
- A second score of the same value gives the same result.

A broken promise raises, and so does any other error. libFuzzer reports both
as a crash and an input that takes more than 5 seconds as a timeout. An input
is one byte of flags followed by UTF-8 text. Bit 0 of the flags is
`ignore_case` and bit 1 `whole_value`. The text is the pattern, a NUL and the
value. The checks are a plain function (`check`), so
`backend/tests/scripts/test_fuzz_patterns.py` runs every seed through them
without Atheris in `scripts/ci`.

`scripts/fuzz [SECONDS]` runs the target in one process for SECONDS (300 by
default). It installs Atheris from the dependency group `fuzz`, which no other
command syncs and the image leaves out. It fuzzes a copy of the seed corpus in
a temporary directory, so new inputs stay out of the repo. A finding goes to
the directory it prints or the one `--findings DIR` names. The script then
fails.

The workflow `fuzz.yml` runs `scripts/fuzz` for 600 seconds on a pull request
that changes the engine, the target, `scripts/fuzz` or the workflow. It runs
for 1800 seconds every week. On a finding it fails and uploads the input as the
artifact `fuzz-findings`. It is not a required check.

The seed corpus in `backend/fuzz/corpus/patterns` holds at most 40 small
files. Each one is a pattern of the unit tests in `backend/tests/unit/patterns`
with a value, written with the target's `encode`. The name says which kind it
is. A `valid-` seed holds a pattern the engine takes and a `refused-` seed one
that it refuses. A `slowest-` seed holds a pattern of `SLOWEST` in
`test_score.py` with its longest value. A new seed follows the same naming.

To act on a finding, reproduce it with the target and the input file:

```sh
cd backend
uv run --locked --group fuzz python fuzz/fuzz_patterns.py FILE
```

A crash, a broken promise or a slow input is a bug of the pattern engine. A
slow input or anything else someone could use against a bwtidy server is a
security issue and goes in a draft security advisory, as `SECURITY.md` says.
Anything else is a bug issue. Add the input as a seed once the fix is in.

## Security scanners in CI

The required `ci` check fails when the `scanners` job in `ci.yml` finds either
of the following:

- A [Semgrep CE](#semgrep-scan) finding of severity `ERROR`
- A [Trivy config](#trivy-config-scan) finding of severity `HIGH` or `CRITICAL`

These scans have had few false positives. Their separate reporting workflows
still send findings of every severity to GitHub code scanning.

Four scanners only report findings. CodeQL flags test code and has more
false positives. Docker Scout reports vulnerabilities in published images
that may need a base image update. Scorecard rates the whole repository.
The ZAP baseline is a passive scan of the demo for manual triage.

## Semgrep scan

[Semgrep CE](https://semgrep.dev) scans the code with these packs of
community rules from its registry:

- `p/python` and `p/fastapi` for the backend, the demo and the scripts
- `p/typescript` and `p/react` for the frontend
- `p/dockerfile` for `Dockerfile`, `demo/Dockerfile` and `demo/edge/Dockerfile`
- `p/secrets` for credentials in any of them

It scans `backend/src`, `backend/fuzz`, `frontend/src`, `scripts` and `demo`
besides the Dockerfiles. The ignore file `.semgrepignore` leaves out the rest,
such as the tests and the docs. It also leaves out the workflows, which CodeQL
scans.

The workflow `semgrep.yml` runs the scan on a pull request or a push to main
that changes the scanned code, `.semgrepignore` or the workflow. It also runs
weekly and on demand. It runs in the image `semgrep/semgrep`, pinned by tag
and digest in the workflow. It names its packs and so needs no semgrep.dev
account. It sends no metrics (`--metrics=off`). It uploads the findings to
code scanning in the category `semgrep`.

Both workflows run `scripts/scanners/semgrep` with the same rule packs and
exclusions. To run the required check locally from the repo root, replace
IMAGE with the `container.image` of the workflow:

```sh
docker run --rm -v "$PWD:/src" -w /src IMAGE \
  scripts/scanners/semgrep --severity ERROR --error
```

Drop `--severity ERROR --error` to see all severities without failing on them.

To triage a new finding, read the rule that the finding names and the lines it
points to:

- A finding that someone could use against a bwtidy server is a security
  issue and goes in a draft security advisory, as `SECURITY.md` says.
- Any other real flaw is a bug issue. The fix changes the code.
- A false positive or a rule that does not fit bwtidy gets an `--exclude-rule`
  with its id in the list `excluded` of `scripts/scanners/semgrep`. A comment
  line above it says why.

Semgrep CE can only exclude a whole rule, by id or by path. The inline
`nosemgrep` comments are not used, as the comments of the repo go on their own
line. `backend/tests/repo/test_semgrep_workflow.py` checks the workflow.

## Trivy config scan

[Trivy](https://trivy.dev) checks the Dockerfiles (`Dockerfile`,
`demo/Dockerfile` and `demo/edge/Dockerfile`) for misconfigurations with
`trivy config`. Trivy has no built-in checks of Compose files, so the
`compose*.yaml` files go unchecked.

The workflow `trivy-config.yml` runs the scan on a pull request or a push to
main that changes a Dockerfile, the ignore file or the workflow. It also runs
weekly and on demand. It installs the Trivy release binary and checks it with
`sha256sum` against the SHA-256 written in the workflow. It uploads the
findings to code scanning in the category `trivy-config`.

To run the same scan locally, download the release tarball of the version in
the workflow (`TRIVY_VERSION`) into an empty directory outside the repo. Check
it against `TRIVY_SHA256` and unpack it. Trivy needs no docker. Then run it
from the repo root:

```sh
trivy config --ignorefile .trivyignore.yaml --severity HIGH,CRITICAL --exit-code 1 .
```

Drop `--severity HIGH,CRITICAL --exit-code 1` to see all severities without
failing on them.

The ignore file `.trivyignore.yaml` holds the findings that do not apply to
bwtidy. Each entry has the check's id, the paths it holds for and a statement
that says why. To triage a new finding, read the check's page that the
finding links to and the lines it names:

- A finding that someone could use against a bwtidy server is a security
  issue and goes in a draft security advisory, as `SECURITY.md` says.
- Any other real flaw is a bug issue. The fix changes the Dockerfile.
- A false positive or a check that does not apply gets an entry in the ignore
  file, limited to the paths it holds for.

To bump the version, download `trivy_VERSION_checksums.txt` and its
`trivy_VERSION_checksums.txt.sigstore.json` from the release. Verify the
bundle with cosign:

```sh
cosign verify-blob trivy_VERSION_checksums.txt \
  --bundle trivy_VERSION_checksums.txt.sigstore.json \
  --certificate-identity https://github.com/aquasecurity/trivy/.github/workflows/reusable-release.yaml@refs/tags/vVERSION \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Set `TRIVY_VERSION` in both `ci.yml` and `trivy-config.yml`. Take `TRIVY_SHA256`
from the line of `trivy_VERSION_Linux-64bit.tar.gz` in the verified file.
Pick a release at least a week old, the cooldown that `.github/dependabot.yml`
uses. Run the scan locally with the new binary and triage what it finds before
the bump goes in.

## The demo stack test

`scripts/demo-stack test` builds the demo image from the worktree, starts
the demo stack (`compose.demo.yaml`) and runs
`demo/tests/stack/test_demo_stack.py` against it, through the edge: a
visitor's whole demo, every refused route, that no bwtidy container reaches
the internet, the cleanup at the end and the limits. What it checks and how
to run a part of it is in [The demo](demo.md#the-stack-test). It takes
about three minutes and about 1 GB of RAM, on a stack of its own beside the
dev stacks. `scripts/demo-stack down` removes it. The deep tier runs it.
Run it after a change to `demo/`, `compose.demo.yaml` or the gateway.

`backend/tests/repo/test_demo_stack_files.py` reads `compose.demo.yaml`,
`demo/Dockerfile` and `demo/edge/Dockerfile` alone, in `scripts/ci`: the
internal networks, the one published port, the one allowed server, the dropped
capabilities, the controller's own user, the Vaultwarden version of the dev
stack, that the edge's files are built in with their own modes and that the
normal image holds no demo code.

## ZAP baseline scan

The [OWASP ZAP baseline](https://www.zaproxy.org/docs/docker/baseline-scan/)
checks the running web UI for what a review by hand would otherwise catch:
security headers, cookie flags, the content security policy and information
leaks. It is a passive scan. It spiders the target for a minute and reports
what it sees in the answers, without attacks.

Its target is the demo stack (`scripts/demo-stack`, see
[The demo stack test](#the-demo-stack-test) above and `dev/demo.md`). The demo is
the one bwtidy that is reachable without a vault login, and it is built from
the checkout, so the scan sees the app, the demo gateway and the edge as they
are in the branch. The spider stops at the demo's consent and start forms, so
it scans the start page, its static files and the edge's own answers.

The workflow `zap-baseline.yml` runs it every week, on demand and on a pull
request that changes `.zap/` or the workflow. It starts the demo stack, runs
`zap-baseline.py` from the `zaproxy/zap-stable` image (pinned by tag and
digest) with the rules file and `-I`, and uploads `zap-report.html` and
`zap-report.json` as the artifact `zap-report`. When a step fails it prints
the stack's state and logs. It brings the stack down on every outcome.
Findings never fail the job: `-I` keeps warnings from failing it and the rules
file sets no alert to FAIL, so only a scan that cannot run fails. It is not a
required check. The baseline script cannot ask for the
reports add-on's SARIF template, so nothing goes to code scanning. At start
the baseline installs and updates its passive scan rules, so a new rule can
report something the week after a ZAP release.

To run it locally, start the stack and point the image at the address it
prints. The image runs as the user `zap`, which must be able to write the
work directory:

```sh
scripts/demo-stack up
mkdir -p zap && cp .zap/rules.tsv zap/ && chmod a+rwx zap
docker run --rm --network host -v "$PWD/zap:/zap/wrk:rw" \
  zaproxy/zap-stable:2.17.1@sha256:d0fa70b1d435b883ed66ab97f8b50a5406dc75e9fbaeef80a8884293c8f9437c \
  zap-baseline.py -t "$(scripts/demo-stack url)" -c rules.tsv \
  -J zap-report.json -r zap-report.html -I
scripts/demo-stack down
```

`.zap/rules.tsv` is the rules file. Each line is tab separated: the alert id,
IGNORE, INFO, WARN or FAIL, and the alert's name in parentheses. An alert that
is not listed stays WARN. `-g FILE` in place of `-c` writes every rule as WARN
to start from. An IGNORE always has a comment line above it that says why,
which `backend/tests/repo/test_zap_baseline_workflow.py` checks.

To triage an alert, read its URLs and evidence in the HTML report and find the
code that sends the answer (the app, `demo/src` or `demo/edge`):

- A false positive, or an alert that does not apply to bwtidy, gets an IGNORE
  line with its reason.
- A real flaw stays WARN and is reported, not fixed in the scan's change.
  Anything someone could use against a bwtidy server or its users goes in a
  draft security advisory, as `SECURITY.md` says. Anything else is a bug
  issue. The fix is its own change, and the next run shows the alert gone.

## Smoke test on a real account

Before a first run on a real vault, check the basics on an account whose
vault you have exported (in the Bitwarden web vault, Tools, Export vault).
Stop at the first surprise.

1. Build and start bwtidy as [Run bwtidy](../docs/how-to/run.md#start-it)
   says. `docker port bwtidy` prints only `8000/tcp -> 127.0.0.1:8765`.
2. Log in as [Log in the first time](../docs/how-to/run.md#log-in-the-first-time)
   says. The console never shows the master password or the session key, and
   `docker logs bwtidy` holds no secret value.
3. Read the grid as [Look at the grid](../docs/tutorial/first-cleanup.md#look-at-the-grid)
   says: one row per item of the web vault plus the tool note, secret cells
   masked.
4. Edit the notes of an item nobody needs and commit it
   ([How edits are saved](../docs/explanation/edits.md)). The Change log shows
   the write with its backup.
5. Roll that edit back with Restore on its row
   ([Change log](../docs/reference/ui.md#change-log)) and check the item in
   the web vault.
6. Make a token and connect a client as
   [Connect an MCP client](../docs/how-to/mcp.md) says, switch MCP on, let the
   agent propose one change and approve it on the
   [Queue](../docs/reference/ui.md#queue) page. The agent sees no secret
   value.
7. Stop it as [Update, stop and logs](../docs/how-to/run.md#update-stop-and-logs)
   says. Should the vault ever be lost, [restore.md](../docs/restore.md)
   brings it back from a backup.
