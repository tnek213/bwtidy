# How bwtidy is built

This page maps the code for someone who changes it. It names the parts and
leads to one page per topic. How bwtidy behaves is in the user docs. How one
function works is in its module's docstring.

`backend/tests/repo/test_architecture_doc.py` checks these pages. Every
backend package and every module directly under `backend/src/bwtidy` is named
on one of them, and so is every frontend directory. Every path they name
exists and every page is in the nav of `zensical.toml`.

## What bwtidy talks to

bwtidy talks to three things outside its container. Your browser loads the web
page and calls the HTTP API. An MCP client such as an AI agent calls the MCP
server with its token. Both reach bwtidy over HTTP.

The vault server is the third. The Bitwarden CLI (`bw`) that each worker
runs makes every read and write of the vault. At each unlock the worker also
asks the server which Vaultwarden version it runs (`bw/server_version.py`).

## The container and its processes

bwtidy is one container with two kinds of process. Both are entry points of
the Python package `bwtidy`. [How bwtidy fits together](explanation/overview.md)
draws them for two accounts.

The gateway (`gateway/`, entry point `bwtidy-gateway`) runs as root and is the
only listener. It serves the web page and the docs site and proxies the API
and MCP requests to the workers.

A worker (`main.py`, entry point `bwtidy`) serves one account for one
session. It runs as the account's own uid on a unix socket. It starts its own
`bw serve` as a child and holds the unlocked vault in RAM. It exits when the
session ends.

## The parts of the code

The frontend under `frontend/src` is a React app. `main.tsx` mounts
`App.tsx`, the gate and the page switch. One directory per page or bar holds
what only that page needs:

- `about/`, `changelog/`, `grid/`, `queue/`, `settings/`, `statistics/` and
  `templates/` the pages
- `appbar/` the app bar
- `backups/` the alert about backups to re-encrypt
- `session/` the account form, the vault login and the unlock

Four directories hold what the pages share:

- `api/` the fetchers and JSON types of the backend's resources
- `shared/` the helpers and small components that belong to no page
- `commit/` the commit tracker of the queued edits
- `theme/` the color mode and the layout

The backend is the Python package `bwtidy` under `backend/src/bwtidy`, by
theme:

- `gateway/` the gateway
- `main.py` the worker's composition root and entry point
- `api/` the browser's door, one route module per resource
- `mcp/` the agent's door with its tools
- `queue/` the review queue that every edit passes
- `writes/` the one write path to the vault
- `session.py` and `worker.py` the session and the worker's life around it
- `backups/` making, keeping and reading the backups
- `vault/` the account's state in RAM
- `operations.py` the operation models and what each touches
- `sections/` the sections of the tool note
- `items/` pure functions and models on items
- `bw/` talking to the Bitwarden CLI
- `patterns/` the pattern engine of the datatypes, which stands alone
- `stats/` the usage stats
- `config.py`, `login_state.py`, `version.py`, `protocol.py`, `logs.py`,
  `timing.py`, `validation.py`, `passphrase.py`, `mcp_token.py` and `db.py`
  the basics that everything above may use

## The topic pages

- [The container](architecture/container.md): the image, its stages, its
  volumes and its limits.
- [The gateway and workers](architecture/gateway.md): what the gateway
  does, how it starts a worker and what it may import.
- [The frontend and the API](architecture/frontend-and-api.md): the frontend's
  directories and the HTTP API between it and the backend.
- [The backend's tiers](architecture/backend.md): the worker's tiers, the hooks
  that call up and the surface of each package.
- [How a write flows](architecture/write-flow.md): one edit from the cell to
  the vault, and the other ways in.
- [Where state lives](architecture/state.md): every place that holds state, and
  the one writer of each kind of data.
- [Enforcing the secret rules](architecture/secrets.md): the places
  that keep secret values out of what they must never reach.
- [Layers and their rules](architecture/layers.md): the import contracts, how
  they are checked and how the architecture changes.
- [Where code and tests go](architecture/new-code.md): the places a new
  operation, section, route, page or setting touches, and the kinds of test.
