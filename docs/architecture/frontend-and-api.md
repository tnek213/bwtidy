# The frontend and the API

The frontend reaches the backend only through HTTP. It defines its request
and response types by hand, and no client is generated from the backend.

## The frontend

The frontend under `frontend/src` uses React, MUI and AG Grid with MUI X's
date picker for date fields. `main.tsx` mounts `App.tsx`. That is the gate
and the page switch. As the gate it shows the account form, the vault login
or the unlock until the app opens. Then it shows the app bar and one page.

React Query holds the server's data. A grid edit posts an operation to
`POST /api/queue` for the worker to write in its next automatic commit. The
commit tracker in `commit/` holds the state of those edits in a React context.
The page refetches its data once the commit settles
([How a write flows](write-flow.md)).

Each page and the app bar is a directory of its own and is independent of the
others: `about/`, `appbar/`, `backups/`, `changelog/`, `grid/`, `queue/`,
`session/`, `settings/`, `statistics/` and `templates/`. A dialog of the grid
is one file in `grid/dialogs/`.

Four directories hold what the pages share, and
[Layers and their rules](layers.md) says what each may import:

- `api/` the backend's resources, one file each with its fetchers and React
  Query keys and JSON types. It also holds `apiFetch` in `api/api.ts` and the
  operation builders in `api/operations.ts`. The rules of a page live in the
  page.
- `shared/` the helpers and small components that belong to no page, such as
  the coordinates (a mirror of `items/coordinates.py`) and the account's
  lifecycle.
- `commit/` the commit tracker, which is `AutoCommitProvider` with its context
  and the unread marks.
- `theme/` the color mode and the layout (Normal or Compact) as well as `Prose`,
  the paragraph with balanced lines.

Running text in a page or dialog goes in `Prose`. It is at most 75 characters
wide with balanced ragged-right lines and is never hyphenated or justified.
A dialog's description gets the width without the balancing. Tables, the
grid and forms keep their own width.

`shared/noPasswordManager.ts` keeps password managers out of every input but
the three login forms. A new input outside them uses it, and so does a cell
editor of the grid.

## The routes of each part

The browser sends every call to the gateway, which proxies it to the worker
([The gateway and the workers](gateway.md)). It can refuse a worker start
with 422 for an account error or 429 for a limit. It answers 503 if the
worker fails to start and 502 if the worker fails to answer. The gateway turns
off FastAPI's Swagger UI and ReDoc pages. Its `/openapi.json` describes the
gateway's own routes.

The table pairs frontend fetchers with the corresponding route modules. The
last column links to where each group is described. The tool note is a vault item
where bwtidy stores settings that travel with the vault.

| Frontend | Backend | What the group does | Where it is described |
| --- | --- | --- | --- |
| `api/account.ts` | `gateway/app.py` | the account the browser opens, before any worker runs | [What the gateway does](gateway.md#what-the-gateway-does) |
| `api/version.ts` | `gateway/app.py` | the version, from the gateway's `/api/health` | [What the gateway does](gateway.md#what-the-gateway-does) |
| `api/session.ts` | `api/session.py`, `api/bwlogin.py`, `api/mcp.py` | the unlock, the heartbeat and log out, the vault login from the web UI and the MCP switch and token | [Logging in](../explanation/login.md), [Connect an MCP client](../how-to/mcp.md) |
| `api/grid.ts` | `api/grid.py` | the vault as a grid and the one route that answers a secret | [Vault](../reference/ui.md#vault), [Secret values and backups](../explanation/secrets.md) |
| `api/queue.ts` | `api/queue.py` | the queue with the UI edits and the decisions | [Queue](../reference/ui.md#queue), [How edits are saved](../explanation/edits.md) |
| `api/changeLog.ts` | `api/operations.py`, `api/backups.py` | the change log and the restore plans, and listing, downloading and deleting backups | [Change log](../reference/ui.md#change-log), [Restore](../reference/ui.md#restore) |
| `api/templates.ts` | `api/templates.py` | the templates section and the matches, and the tool note's rename back and keep name | [Templates](../reference/ui.md#templates), [Renaming the note](../explanation/tool-note.md#renaming-the-note) |
| `api/datatypes.ts` | `api/datatypes.py` | the datatypes section and the live pattern checks | [Datatypes](../reference/ui.md#datatypes) |
| `api/generator.ts` | `api/generator.py` | the generator settings and an example value | [Settings](../reference/ui.md#settings) |
| `api/statistics.ts` | `api/statistics.py` | the numbers of the Statistics page | [Statistics](../reference/ui.md#statistics) |
| `api/settings.ts` | `api/settings.py` | the display settings | [Settings](../reference/ui.md#settings) |
| `api/deleteData.ts` | `api/account.py` | deleting the account's data, or the whole account | [Settings](../reference/ui.md#settings), [Accounts and their directories](gateway.md#accounts-and-their-directories) |

A few fetchers sit outside `api/` because only one page needs them.
`grid/toFill.ts` calls `api/grid.py` for the
[list of secret fields still to fill in](../explanation/tool-note.md#how-bwtidy-writes-it).
`grid/normalize.ts` calls the same module for
[near-duplicates](../reference/ui.md#header-menu). `grid/formats.ts` calls
`api/datatypes.py` to check a value against a saved datatype.
`commit/autoCommit.ts` calls `api/queue.py` for the auto-commit status and
settings and to commit now
([How edits are saved](../explanation/edits.md#the-queue-and-the-auto-commit)).
`shared/account.ts` logs out through `api/session.py` and clears the routing
cookie through `gateway/app.py`. `POST /api/operations` in
`api/operations.py` is for scripts and test setup
([How a write flows](write-flow.md#the-other-ways-in)).

## The conventions of the API

- A route raises a domain error and `api/errors.py` answers it with its
  status. `validation.py` rejects an invalid request body with 422 and never
  quotes the submitted values.
- The shared helpers of `api/api.ts` throw `ApiError` with the status and any
  parsed JSON body. They notify `onLocked` listeners for any 401, which
  returns the browser to the account or login screen.
- A route that needs an unlocked vault takes `Session` from `api/deps.py`,
  which gives 401 without a valid session cookie.
- A poll that passes the background option carries `X-Bwtidy-Background: 1`,
  so the session dependency skips its activity update. Otherwise a page left
  open would keep the session alive.
- The data deletion and CLI logout routes give 403 without
  `X-Bwtidy-Request: 1`. A page on another site would need a preflight to
  send that header.

An MCP client reaches the same listener at `/mcp` or a path below it. The
[MCP tools](../reference/mcp-tools.md) page lists the tools.
