# The gateway and workers

The gateway is the container's only listener and runs as root. Each worker
serves one account as that account's uid. Keeping them apart means the process
that faces the network holds no vault, and one account's worker cannot read
another account's files.

## What the gateway does

The gateway serves the built frontend at `/` and the docs site at `/docs/`.
It keeps the browser's routing cookie. It answers `/api/health` itself and
proxies the rest of `/api/*` to the worker of that cookie's account. It
proxies `/mcp` to the worker of the bearer token's account, and the worker's
`mcp/` checks the token again. [How a request is routed](#how-a-request-is-routed)
draws its answers.

A vault login for a new account makes the gateway create the account's
directory. When the browser unlocks or starts a vault login, the gateway
starts the account's worker. Before a worker runs it answers from the account
directory whether the account exists and whether it is pending and has its CLI
logged in. A worker exits when its session ends, and the gateway acts on a
delete marker it left.

The routing cookie only picks the worker and authorizes nothing, since anyone
who knows an account's server and email gets one. Only the session cookie or
the account's MCP token ends a session or logs the CLI out. A new login while
a session runs must give that session's master password, which the worker
checks against a slow hash in `session.py`.

Every answer of the gateway carries three headers for the browser, set by
the outermost middleware in `gateway/headers.py`. `X-Frame-Options: DENY` and
the policy's `frame-ancestors 'none'` keep every other page from showing
bwtidy in a frame. `X-Content-Type-Options: nosniff` makes the browser take an
answer as the type it names. The `Content-Security-Policy` lets a page load
and run only what the gateway serves, so the frontend has no inline script.
The docs site's theme needs inline scripts and a search worker, so the paths
under `/docs` get a policy that allows those two.

With `BWTIDY_STATS=1` the gateway also records the usage stats of the requests
it proxies in a file of its own. The code for that is in `stats/`
([Usage stats](#usage-stats)). `create_gateway_app` takes extra routers and an
`on_worker_exit` hook as well. The routers come after the gateway's own routes
and before the docs site and the static files. So an outside package such as
the demo can wrap the gateway without bwtidy knowing about it. A failure of
the hook is logged by its type alone and never stops the gateway.

Unless the usage stats are on the gateway never parses, logs or stores
anything that passes through the proxy. Its log names the accounts and their
uids as well as the starts and exits of workers. It also notes when a
session request starts and what status it got, so a frozen login shows
where it stopped.

## How a request is routed

The gateway decides where a request goes by its path and then by its routing
cookie or its MCP token.

```graphviz alt="The gateway answers a health check, its own account routes, the routers a wrapper passes in, the documentation site and the static files itself. A request to /mcp or below goes to the worker of the account whose unexpired token it carries when that worker runs, or else gets a 401 or a 503. A request under /api/ needs a routing cookie that names an account, or it gets 401 No account. While the cookie notice waits for the browser's consent it gets 403. An unlock or a vault login first makes sure the account's worker runs and answers, starting or replacing it, and may be refused with 401, 422, 429 or 503. Any other request goes to the running worker, or gets 401 No account when none runs."
digraph {
  nodesep=0.35
  ranksep=0.35
  fontname="sans-serif"
  node [fontname="sans-serif" fontsize=13 shape=box style="rounded,filled" fillcolor="#ffffff" color="#5c6bc0" margin="0.12,0.06"]
  edge [fontname="sans-serif" fontsize=12 color="#455a64"]
  request [label="A request" fillcolor="#e8eaf6"]
  path [label="Which path?"]
  own [label="The gateway answers:\nhealth, account routes,\nextra routers if any,\nthe docs site, the static files" fillcolor="#e8eaf6"]
  token [label="Does the bearer token\nmatch an unexpired token?"]
  mcprun [label="Does that account's\nworker run?"]
  cookie [label="Does the routing cookie\nname an account?"]
  consent [label="Is consent missing while\nthe cookie notice is on?"]
  click [label="Is it POST /api/session\nor POST /api/bw-login?"]
  start [label="Make sure the worker runs:\nstart it or replace one\non its way out"]
  running [label="Does its worker run?"]
  worker [label="Proxied to the worker" fillcolor="#f1f8e9" color="#558b2f"]
  node [fillcolor="#fff3e0" color="#e65100"]
  mcp401 [label="401"]
  mcp503 [label="503 locked"]
  noaccount [label="401 No account"]
  refused [label="401, 422, 429 or 503"]
  noconsent [label="403"]
  request -> path
  path -> own [label=" /api/health, /gateway/,\n /docs and the rest"]
  path -> token [label=" /mcp and below"]
  path -> cookie [label=" /api/"]
  token -> mcp401 [label=" no"]
  token -> mcprun [label=" yes"]
  mcprun -> mcp503 [label=" no"]
  mcprun -> worker [label=" yes"]
  cookie -> noaccount [label=" no"]
  cookie -> consent [label=" yes"]
  consent -> noconsent [label=" yes"]
  consent -> click [label=" no"]
  click -> start [label=" yes"]
  click -> running [label=" no"]
  start -> refused [label=" refused"]
  start -> worker [label=" it answers"]
  running -> worker [label=" yes"]
  running -> noaccount [label=" no"]
}
```

- The routing cookie names the account rather than the worker, so it reaches
  the account's next worker too. The gateway keeps the map from cookie to
  account in RAM, and after a restart the frontend opens the account again.
- The gateway takes its own cookie out of every request it proxies. It drops
  every `Set-Cookie` of a worker that would set it, so a worker cannot move a
  browser to another account. It proxies through a bare transport rather than
  a client, whose cookie jar would carry one browser's session cookie into
  another browser's requests.
- An MCP request is routed by the hash of its bearer token, which the
  account's directory holds. It never starts a worker.
- Only an unlock or a vault login starts a worker, as both need a
  credential. Anyone who reaches the page can try one, so the starts are
  capped by `BWTIDY_MAX_PENDING` and `BWTIDY_MAX_WORKERS`. One worker per
  account runs at a time.
- Proxied requests have no timeout, as logins, backups and MCP streams are
  long on purpose. Only the gateway's shutdown cuts them off.

## Accounts and their directories

The gateway alone makes, gives away and deletes the account directories and
the account directories under the backups root. It does so as root and under
a lock per account. [How accounts are kept apart](../explanation/isolation.md)
says what each uid owns.

- It makes an account's directory at its first vault login, under the
  temporary name `.new-EMAIL`, and renames it into place once its uid owns
  everything in it. So an interrupted creation leaves no account. A name
  with a dot in front never is an account.
- A directory that still has `.pending` when its worker exits is deleted, as
  its login never succeeded. So is one with the delete marker, together with
  its backups.
- It refuses an account directory owned by root, by a uid at or below
  `BWTIDY_UID_BASE` or by the owner of another account directory. No worker
  ever starts as root.
- It never reaches or deletes an account's directory through a symlink. Only
  the backups root itself may be one, and it lies outside the accounts
  directory. An account's uid owns its directories and could otherwise point
  the gateway at another account's files.
- It reads only three files of an account, and only when the file is a
  regular file owned by the account's uid. When two accounts hold the same
  MCP token hash, neither is used.
- It checks that a server resolves to a public address when the account
  form names it and again right before `bw login`. `bw` resolves the name
  itself afterwards, so the second check narrows a DNS rebinding race but
  cannot close it.

## Stopping processes

Every `bw` process of an account shares one CLI state file in the account's
`bw/` directory, which `bw` rewrites whole under a lock directory. A SIGKILL
in the middle leaves an empty file (a logged out CLI) or a stale lock that the
other `bw` processes wait on. So the stops follow these rules:

- Every `bw` the backend starts gets SIGTERM first and SIGKILL only when it
  is still there 5 seconds later (`bw/process.py`).
- A session's end stops a background backup between its steps and waits for
  the `bw` that runs. A lock of `bw serve` that does not answer in time still
  runs, so the next login waits for it instead of restarting `bw serve`.
- Every wait of a session's end and of a worker's shutdown has a limit, so a
  frozen `bw serve` or vault server cannot hold a worker for long. The
  limits are named in `session.py`, `queue/autocommit.py` and `main.py`.
- At its shutdown the gateway gives the requests in flight 10 seconds. Then
  it sends SIGTERM to each worker alone, whose clean shutdown still needs its
  `bw serve`. A worker still there after 120 seconds (`STOP_TIMEOUT` in
  `gateway/workers.py`) is killed with its whole process group. So no
  `bw serve` with an unlocked vault outlives its worker.
- Docker's stop waits longer than all of that (`stop_grace_period` in
  `compose.yaml`), as its kill would hit every `bw` at once.

## Usage stats

With `BWTIDY_STATS=1` the gateway records the usage stats and a worker never
does. Only the gateway sees the requests of every account, and a worker's
uid cannot write the gateway's file. What the file keeps is in
[Configuration](../reference/configuration.md#usage-stats).

- The gateway reads a copy of what it proxies and keeps only names: route
  templates, MCP tool and method names and exception types. It never keeps a
  path, an id, an argument or a message.
- A worker that the gateway started with the stats on tells it the names it
  may count. It reports an unhandled error as its type and its frames in
  bwtidy's code, in a header of the 500 that the gateway always strips.
- The file's schema moves up through the numbered steps of `MIGRATIONS` in
  `stats/db.py`, as its rolled up days and errors are kept for good.

The gateway asks for the names in the background. Every five seconds the
recorder writes the pending requests if it has the names. Without them it
writes the batch when the oldest request has waited 30 seconds or the batch
has at least 128 requests. It also writes the batch at shutdown. Operations
that need the missing names count as `other`. Capacity samples and demo page
views never wait for names.

## What the gateway may import

The gateway imports only from the worker's Foundation tier
([The backend's tiers](backend.md)). That includes modules such as `config.py`
and `login_state.py` as well as parts of `stats/`. It never imports `db.py` or
`stats/report.py`, which reports the worker's stats and brings the MCP SDK
along. So the gateway never opens an account's database and stays small.

What the gateway, the worker and the frontend all read lives in
`protocol.py`. That covers the cookie names and the headers as well as the
file names of the account directory and the backup file name. The gateway and
the worker never share state in RAM. They agree only on these names and on
the files of the account directory ([Where state lives](state.md)).
