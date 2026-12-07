# The gateway and the workers

The gateway is the container's only listener and runs as root. Each worker
serves one account as that account's uid. Keeping them apart means the process
that faces the network holds no vault, and one account's worker cannot read
another account's files.

## What the gateway does

The gateway serves the built frontend at `/` and the docs site at `/docs/`.
It keeps the browser's routing cookie. It answers `/api/health` itself and
proxies the rest of `/api/*` to the worker of that cookie's account. It
proxies `/mcp` to the worker of the bearer token's account, and the worker's
`mcp/` checks the token again ([spec.md, MCP](../spec.md#mcp)).
[Routing cookie and proxy](../spec.md#routing-cookie-and-proxy) describes its
answers.

A vault login for a new account makes the gateway create the account's
directory. When the browser unlocks or starts a vault login, the gateway
starts the account's worker. Before a worker runs it answers from the account
directory whether the account exists and whether it is pending and has its CLI
logged in. A worker exits when its session ends, and the gateway acts on a
delete marker it left.

With `BWTIDY_STATS=1` the gateway also records the usage stats of the requests
it proxies in a file of its own. The code for that is in `stats/`
([spec.md, Usage stats](../spec.md#usage-stats)). `create_gateway_app` takes
extra routers and an `on_worker_exit` hook as well. The routers come before
the docs site and the static files. So an outside package such as the demo
can wrap the gateway without bwtidy knowing about it
([spec.md, Extra routes and the exit hook](../spec.md#extra-routes-and-the-exit-hook)).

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
