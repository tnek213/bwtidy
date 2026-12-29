# bwtidy

The docs are the specification of bwtidy. The user docs under `docs/` say how
bwtidy behaves, the [architecture](docs/architecture.md) pages the decisions
that shape the code, and the code its own contracts (payloads, file formats,
schema columns, constants). Read the page that covers a behavior before
changing it, and update it in the same commit. Where a rule is unclear from the
docs, improve the docs.

That rule is for the maintainer's agents. Human contributors may leave the docs
to the maintainer, so an agent reviewing a contributor's pull request does not
ask for docs changes.

## Layout

- `backend/` FastAPI app, Python 3.13, managed with uv.
    - Package `bwtidy` in `backend/src/bwtidy/`. Its packages by theme (`bw/`,
      `items/`, `sections/`, `vault/`, `backups/`, `writes/`, `queue/`,
      `api/`, `mcp/`, `gateway/`) sit beside a few flat modules (the basics,
      `operations.py`, `session.py`, `worker.py` and `main.py`).
    - Tests in `backend/tests/`: `unit/` (mirrored on the packages),
      `scripts/`, `repo/`, `integration/` and `e2e/`. The helpers they share
      are in `support/`.
- `frontend/` React + TypeScript + Vite, MUI for components, AG Grid
  Community for the grid. Tests next to the code (`*.test.tsx`), vitest.
- `scripts/` helper scripts without `.py` suffix, Python unless a shell
  one-liner is clearer. The package `scripts/devlib/` is what they share, each
  script a command line over it (`scripts/docs-site` imports none of it).
- `tools/markdownlint/` the npm folder of markdownlint-cli2, a tool of the
  repo that bwtidy does not ship. Its custom rules are in `rules/` (see
  [Writing docs](#writing-docs)).
- `docs/` the user docs, from `docs/index.md` into four folders: `tutorial/`,
  `how-to/`, `reference/` and `explanation/`. Beside them:
    - [docs/architecture.md](docs/architecture.md), how it is built, with a
      page per topic in `docs/architecture/` (read it before changing
      structure)
    - `docs/contributing.md`, cards that lead to the issue forms and the repo's
      contributing files, and how to add a diagram
    - `docs/restore.md`, a how-to that every backup holds as RESTORE.md, and
      `docs/restore.py`, the restore script that every backup holds beside it
- `dev/` the developer guide and the dev vault's fixture:
    - `dev/README.md`: set up, the commands, the credentials
    - `dev/dev-vault.md`: the dev stacks, the snapshot, the fixture
    - `dev/testing.md`: the suites and how to write a test
    - `dev/patches.md`: the security patches of dependencies and when each can go
    - `dev/release.md`: merging pull requests, the version and how to write
      its release notes, releasing with `scripts/release` and the workflow
      `release.yml`, the docs site and the image
    - `dev/demo.md`: the design of the public demo
    - `dev/agents/`: the settings of the engineering skills (see
      [Agent skills](#agent-skills))
    - `dev/adr/`: the decision records, which never contradict
      [the architecture](docs/architecture.md)

## Checks

`scripts/ci` runs the checks in three tiers. Its five fast groups run side by
side: Repo and docs, Backend lint and types, Backend pytest, Demo and Frontend.

- `--tier normal` (the default) runs every fast check and the integration and
  e2e files that cover the change. It must pass before every commit.
- `--tier quick` checks only what the change from `origin/main` touches.
  Backend pytest is scoped to the mirrored test directories.
- `--tier deep` runs the full integration and e2e suites plus the docs
  screenshots and the demo stack test.
- `--fix` lets markdownlint and ruff fix what they can.

The workflow `.github/workflows/ci.yml` runs the fast groups for every push to
main and every pull request. [Testing](dev/testing.md#the-check-tiers) has the
path mapping and group details.

### Running tests

- One backend test file:
  `cd backend && uv run --locked pytest tests/unit/writes/test_path.py`. The
  tests of the scripts are under `tests/scripts`, the checks on the repo under
  `tests/repo`.
- One frontend test file: `cd frontend && npx vitest run src/x.test.tsx`.
- One integration test file:
  `scripts/integration tests/integration/test_x.py`.
- One e2e test file: `scripts/e2e tests/e2e/test_x.py`.
- One test of an integration or e2e file: add `-k NAME`.

While you change code, run only the test that fails (a file path, `-k NAME`,
`-x`, or `--lf` for the last failures). Run the whole suite once at the end,
not after every change.

The full integration and e2e suites run on up to three dev stacks of the
worktree. Set the number with `--stacks N`. A test path or `-k` runs on one
stack by default. `scripts/dev-vault down` stops every stack of the worktree
(see dev/dev-vault.md, "Several stacks").

### What a change brings along

- A change to what the UI does comes with an e2e test in `backend/tests/e2e`.
  `scripts/e2e` runs these browser tests against a fresh dev vault (see
  dev/testing.md).
- A change to what a user sees updates the page under `docs/` that covers it
  (reference, how-to or explanation) in the same commit.
- A change to `demo/`, to `compose.demo.yaml` or to what the gateway routes
  reruns `scripts/demo-stack test`. It runs the demo's stack test
  (`demo/tests/stack`) against the demo stack of `compose.demo.yaml` (see
  dev/demo.md, The stack test). Its checks of the refused routes and of the
  missing route to the internet are never weakened to make it pass.
- A change to an MCP tool (its name, annotations, parameters or description)
  reruns `scripts/mcp-reference` and commits the `docs/reference/mcp-tools.md`
  it writes in the same commit. `scripts/ci` fails while the file is stale.
- A change that alters what a docs test in `backend/tests/e2e/docs` shows
  reruns those tests (`scripts/docs-shots -k NAME`). It commits the changed
  images in `docs/images` in the same commit.

### Screenshots and the pre-push hook

`scripts/install-hooks` installs the pre-push hook once per clone. The hook
runs the quick tier on branch pushes and the normal tier for pushes to main or
a tag.

A push that touches `frontend/src/` or `backend/tests/e2e/docs/` also takes
every screenshot again. When the images change, the hook commits them as "Take
the docs screenshots again" and stops the push. Push again to send that commit
([The pre-push hook](dev/testing.md#the-pre-push-hook)).

A new or renamed image keeps `scripts/docs-lint` passing:

- Link every image from a Markdown file.
- Check that every image link points to a file.
- Give every picture non-empty alt text that says what it shows.

### Dependencies

Dependencies change only through the lock files, as a dev step whose changed
lock file goes into the commit:

- `uv add` or `uv lock` in `backend/`, then `scripts/demo-lock`, which locks
  `demo/uv.lock` (the demo's own project) at the backend's versions
- `npm install` in `frontend/`, `docker/bitwarden-cli/` (the image's Bitwarden
  CLI) or `tools/markdownlint/` (markdownlint-cli2, which lints the Markdown
  files)

Every build and test installs from them locked (`uv sync --locked`,
`uv run --locked`, `npm ci`). It fails on a lock file that is out of date
instead of updating it, so a commit builds and tests the same anywhere.

A dependency is declared with a compatible range or an exact pin. X.Y.Z is the
version the lock holds:

- npm's caret `^X.Y.Z` in a `package.json`
- a lower bound and `<X+1` in `backend/pyproject.toml` or
  `demo/pyproject.toml` (`<0.(Y+1)` for 0.Y.Z)

A security patch of a dependency (an npm override, a Debian package upgraded in
a Dockerfile, a uv override or constraint) gets its row in `dev/patches.md` in
the same commit, and the row goes when the patch does.

`scripts/update-deps` updates everything within those ranges. It lists what
lies beyond them for a person to decide. The Dockerfile pins its images by tag
and digest, and the workflows pin their actions by commit SHA (the tag in a
comment above). Dependabot proposes updates.

Write permissions of a workflow go on the job that needs them, never on the
workflow: its top-level `permissions` grants no write (`contents: read`,
`read-all` or `{}`), and a job that needs one has its own `permissions` with a
comment line above saying why.

The image builds the Bitwarden CLI from Bitwarden's source, the commit that
`docker/bitwarden-cli/source.json` pins (the Dockerfile's stage
`bitwarden-cli-source`). It takes the packages the CLI brings along from
`docker/bitwarden-cli/package-lock.json`. To bump the CLI:

1. Set the version of `@bitwarden/cli` in `docker/bitwarden-cli/package.json`.
2. Run `npm install` there.
3. Run `scripts/update-deps --cli-pin`. It sets the tag `cli-vVERSION` and its
   commit in `source.json` and the version in `docs/restore.py`, the one place
   besides `package.json` that names it.

Dependabot's pull request for the CLI gets that commit from the workflow
`dependabot-cli-pin.yml` (dev/release.md).
Dependabot's pull requests for the backend and the frontend get the fresh
`demo/uv.lock` and `frontend/src/about/thirdParty.json` from the workflow
`dependabot-refresh.yml` (dev/release.md).

## Writing docs

### Kinds of pages and tone

Each page of the user docs (in the four folders, and `docs/restore.md`) is one
of the four kinds of <https://diataxis.fr>: a tutorial, a how-to, a reference or
an explanation. Keep pages succinct. A fact lives on one page and others link
to it.

Be helpful and professional, with a relaxed tone that speaks to the reader as
"you". The docs describe what happens, in the present or future tense, never
what happened in one run.

### Sentences, lists and sequences

- Write without semicolons.
- A colon only introduces a list block.
- A sentence has at most one comma and a paragraph at most two.
- A bullet list is for parallel items that can be read in any order. Sentences
  that follow from each other are paragraphs. New text follows both.
- A sequence is prose, not a numbered list, because a page already runs from
  top to bottom. Numbers stay only in a tutorial or a how-to, where the reader
  keeps their place while clicking through the app.

### Bitwarden and Vaultwarden

The shared introduction names both products and says that "your vault" and
"your server" mean them. Elsewhere the docs say "your vault", "your server",
"the vault login" and "a vault app". A product's name stays where the text
depends on it: the Bitwarden CLI, licensing, premium rules, a difference
between bitwarden.com and Vaultwarden, the export format and released notes.
`docs/explanation/overview.md` and a page a reader may land on directly name
both products once near the start when what they say holds only for them.

### Markdown and markdownlint

markdownlint checks every Markdown file of the repo against the settings in
`.markdownlint-cli2.jsonc` (`scripts/ci`), and `scripts/ci --fix` fixes what it
can. Text is wrapped by hand at 80 characters outside code blocks, tables and
headings, as markdownlint wraps nothing. The VS Code extension markdownlint
(`DavidAnson.vscode-markdownlint`) reads the same file and shows the same
findings in the editor, the custom rule only in a trusted workspace.

The custom rule BWT001 (wrapped-line-list-marker) reports a wrapped line in the
first paragraph of a list item when the line starts with a number and a period
(or `-`, `*` or `+`) and a space. The docs site starts a new item there and
drops the marker, while GitHub keeps the line in the text. Move the line break
so the marker ends the line before.

### Screenshots, boxes and layouts

- UI that is used often gets a screenshot from the docs suite.
- The text refers to a numbered mark in a screenshot with its circled digit
  after a no-break space (U+00A0), as in Search ①. `scripts/docs-lint` checks
  the space.
- A prerequisite, a tip or a warning that matters may go in a box, written as
  GitHub's alert (`> [!NOTE]`, `> [!TIP]` or `> [!WARNING]`).
- A directory layout is drawn as a tree in a `text` code block.
- Cards (`<div class="grid cards" markdown>`) are for a landing page.
- No content tabs and no `!!!` admonitions. GitHub shows these pages too, and
  every backup holds `docs/restore.md` as plain text, where that syntax turns
  into code blocks.

### How-to guides of the web UI

- A how-to guide of the web UI can be followed on a fresh demo vault. It holds
  the dev fixture's personal vault (`dev/fixture-personal.json` with its
  attachments and trash).
- It names the items it uses, and no two such guides use the same item. So
  they work in any order. A guide that needs an item the fixture lacks adds one
  with a name no test uses.
- Each step has a screenshot from the docs suite.
- When MCP tools can do the task, the guide has a tip box with an example
  prompt that names its items, in the shape below.
- The setup guides (`run.md`, `mcp.md`, `run-demo.md`) and `docs/restore.md`
  are not guides of the web UI.

The tip box has this shape:

```text
> [!TIP]
> An agent connected through [MCP](mcp.md) can do this too. Ask it something like "PROMPT". Then approve its proposals on the [Queue](../reference/ui.md#queue) page.
```

### Shell commands for Linux, macOS and Windows

The one exception to the rule against tabs is shell commands for Linux, macOS
and Windows. They are written as a group of three in plain Markdown:

1. A paragraph that is exactly `Linux:`, directly followed by a
   ```` ```sh ```` block.
2. A paragraph that is exactly `macOS:`, directly followed by a
   ```` ```sh ```` block.
3. A paragraph that is exactly `Windows:`, directly followed by a
   ```` ```powershell ```` block.

Only a blank line goes between each label and its block. Each block holds that
system's commands with a short comment line above each command. The labels are
plain paragraphs, not bold, as markdownlint's MD036 takes a bold line for a
heading. `scripts/docs-site build` turns each group into three linked tabs in
its copy of the docs only. It fails on a label without its block or on a group
that lacks one of the three (dev/release.md, "The documentation site").

### Diagrams

A complicated section gets a diagram when a picture makes it easier to follow,
of the type that fits the content best.

A diagram is a fenced code block whose language is a Kroki diagram type
(`mermaid`, `plantuml`, `d2`, `graphviz` or any other type <https://kroki.io/>
lists). `alt="WHAT IT SHOWS"` follows the type, as in this opening fence:

````text
```mermaid alt="The gateway starts one worker per account"
````

`scripts/docs-lint` reports a diagram without alt text.

An editor's Kroki preview (such as a Kroki extension of VS Code) shows the
diagram while you write. The docs build turns it into a picture (dev/release.md,
"Diagrams").

### Shared texts

`README.md` and `docs/index.md` share three texts, each the same in both. A
change to one changes the other:

- the introduction, between the comments `<!-- intro: ... -->` and
  `<!-- end of intro -->`
- the beta note, the box "Made with AI" (`> [!NOTE]`) under the heading Beta
  software
- the list under "At a glance"

`docker/hub-overview.md` is the image's overview on Docker Hub (dev/release.md,
"The Docker Hub overview"). It shares three texts with `README.md`: the
introduction, the beta note and the paragraph that starts "bwtidy is an
independent project".

- Its note is a plain quote without the `> [!NOTE]` line, as Docker Hub
  shows an alert's text without formatting.
- Every link in it is absolute (`https://`).
- It describes the tags, the port, the volumes and the settings of the image.
  A change to one of them updates it too.
- `backend/tests/repo/test_docker_hub_overview.py` checks the shared texts,
  the links and the size. It also checks that every variable the overview
  names is in the configuration reference.

The banner on every page of the site (`overrides/main.html`) links to the one
in `docs/index.md`.

### Pages and links

- A new page gets its line in the nav of `zensical.toml`.
- A page links only to pages and images under `docs/` and names another repo
  file as code. Otherwise the site's strict build in `scripts/ci` fails
  (`scripts/docs-site`).

## Rules

<!-- markdownlint-disable MD038 -->

- Never touch a real vault. Never use the host's Bitwarden CLI state
  (`~/.config/Bitwarden CLI`), never run `bw` on the host against
  bitwarden.com. Integration tests use the Vaultwarden dev stack only.
- Secret values (see docs/explanation/secrets.md) never reach logs, SQLite,
  test output, error messages or MCP responses.
- Comments go on their own line above the code they describe, never trailing.
  Only comment a non-obvious gotcha, never restate the code.
- Comments in the backend start with `## `, the convention of the code.
- No semicolons or em dashes (nor ` -- ` as a dash) in text aimed at humans:
  comments, docstrings, strings, log messages, UI text, docs. Split the
  sentence or use a comma, colon or parentheses. Code syntax is fine.
  Docs pages follow the stricter rules under Writing docs.
- The architecture (`docs/architecture.md` with its pages under
  `docs/architecture/`, and the contracts that
  [Changing the architecture](docs/architecture/layers.md#changing-the-architecture)
  lists) changes only when the maintainers change it. A change fits into it.
    - An agent whose change does not fit stops and says why, instead of moving
      modules, loosening a contract or adding an exception.
    - A change to the architecture updates the document and the contract in
      the same commit.
    - The ADRs in `dev/adr/` record the decisions one by one, with the
      options turned down that are worth remembering. Taken together they
      never contradict the architecture pages. An ADR that changes the
      architecture updates its pages in the same commit, and a change to the
      pages that overturns an ADR replaces it (`dev/agents/domain.md`).
- Treat the GitHub repo (<https://github.com/tnek213/bwtidy>) as public. Every
  link to the source, the license or another repo file points into this repo,
  never elsewhere (gnu.org, fsf.org, a copy of the text).
- Stored data (the SQLite schema in `db.py`, the bwtidy note's sections, the
  backup layout, the settings keys) has one current format, the one the code
  writes and reads. The code reads no other.
- Name no person in the repo apart from the copyright lines (README.md's
  License section, the About page, the authors in `backend/pyproject.toml`)
  and the thanks to a contributor in `docs/releases.md` (dev/release.md, The
  release notes). A rule carries no date, no history and no author, and needs
  no reason.
- Examples use placeholder hosts such as <https://bwtidy.example>.
- Commit messages follow the style in
  [CONTRIBUTING.md](CONTRIBUTING.md#commits). An agent writes the subject
  only, never a body, and keeps it at most 72 characters.
- A pull request with a user-visible change adds its bullet under Unreleased
  in `docs/releases.md`, as dev/release.md (The release notes) says. The
  check of `ci.yml` fails without it (`scripts/release check-pr`), unless the
  pull request has the label `no release note` or adds the entry of the
  version it releases.

## Agent skills

### Issue tracker

GitHub issues in `tnek213/bwtidy`, apart from release, deploy and sensitive
security work. Issues wait in the backlog until a sprint plans them. See
`dev/agents/issue-tracker.md`.

### Triage labels

The five default labels (`needs-triage`, `needs-info`, `ready-for-agent`,
`ready-for-human`, `wontfix`). See `dev/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` at the root and ADRs in `dev/adr/`, which
never contradict the architecture pages. See `dev/agents/domain.md`.

<!-- markdownlint-enable MD038 -->
