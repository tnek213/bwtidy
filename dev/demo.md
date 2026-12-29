# The demo

The public demo of bwtidy: a visitor clicks Start demo and gets a vault of their
own, seeded like the dev vault's personal part, for one session. This page is
the design every part of the demo follows. When a part of the demo changes what
this page says, the page changes in the same commit.

The demo is its own image, built `FROM` the normal bwtidy image, adding the
Python project in the top-level folder `demo/` (package `bwtidy_demo`). The
normal image contains no demo code: the Dockerfile copies everything under
`backend/src` into it, so the demo code lives outside `backend/`. bwtidy
itself knows nothing of the demo. The demo wraps the gateway through the two
parameters of `create_gateway_app` (docs/architecture/gateway.md): `routers`
for its own pages and `on_worker_exit` to delete a visitor's account when its
worker exits.

## Components and networks

`compose.demo.yaml` runs five containers:

| Container     | Image                       | What it does                                                                                                    |
| ------------- | --------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `init`        | the demo image              | writes the stack's secrets into the `secrets` volume, sets the owners of the secrets and the ledger, then exits |
| `vaultwarden` | `vaultwarden/server:1.37.4` | the demo's own server, HTTPS with the self-signed certificate of `init`                                         |
| `demo`        | the demo image              | bwtidy's gateway wrapped by `bwtidy_demo`, and the workers it starts                                            |
| `controller`  | the demo image              | the pool of ready vaults, and the deletion of Vaultwarden users                                                 |
| `edge`        | nginx                       | the only published port, rate limits, proxies to `demo`                                                         |

The version of Vaultwarden is the dev stack's (`compose.dev.yaml`), so the
demo runs against the server the tests run against. The demo image has bw
and Python already (it is the bwtidy image), so the controller is the same
image with another command.

Three networks:

- `back` (`internal: true`): `vaultwarden`, `demo` and `controller`.
- `front` (`internal: true`): `edge` and `demo`.
- `public` (a normal network): `edge` only. Its bridge has a fixed name
  (`DEMO_PUBLIC_BRIDGE`), so the host's firewall can limit what it reaches
  (Limit the way out).

`init` needs no network (`network_mode: none`). An internal Docker network
has no route out of the host, so only the edge can reach anything outside
the stack, and only the edge can be reached from outside. Who reaches what:

- `edge` reaches `demo` on its gateway port, nothing else. It is not on
  `back`, so it can reach neither Vaultwarden nor the controller.
- `demo` reaches `vaultwarden` (each worker's bw) and the controller's HTTP
  API.
- `controller` reaches `vaultwarden`: the registration, `bw import` and the
  admin API.
- `vaultwarden` reaches nothing: it answers on `back` and sends no mail, no
  push and no icon requests (see Vaultwarden settings).

Every container has a read-only file system, drops all capabilities (the
`demo` container keeps the six that `compose.yaml` gives bwtidy, the edge the
four nginx needs to bind port 80 and start its workers, `init` keeps `CHOWN`
to give the secrets and the ledger their owners) and sets
`no-new-privileges`. What must be written is a tmpfs or a volume.

The controller runs as a user of its own (see Controller). `init`, `demo`
and Vaultwarden run as root: `init` sets the owners, the gateway starts each
worker as its account's uid and Vaultwarden's image runs as root.

`depends_on` orders the start and, with `restart: true`, what compose
restarts when it makes a container anew: a new `vaultwarden` container is
empty, so `controller` and `demo` restart with it, and nginx looks the name
`demo` up once, so `edge` restarts with a new `demo` container. That holds
for what compose does (`up` after a changed setting). A container that
crashes restarts alone (`restart: unless-stopped`).

Containers on one network can reach each other's ports, so the controller
and Vaultwarden's admin page also check a token (see Secrets): the network
keeps the outside out, the tokens keep a worker or a bug in `demo` from
anything but what it is meant to call.

## Start flow

1. `GET /demo` serves the start page from the wrapper (the template
   `bwtidy_demo/templates/start.html`), on the same origin as bwtidy: what the
   demo is, that the vault is deleted when the session ends (with the idle
   timeout and `DEMO_SESSION_MAX` in minutes), never to enter one's own
   details. The first visit shows Accept and Decline in a plain HTML form.
   The id of the cookie text and the class of the form avoid words such as
   cookie, consent and notice, because content blockers hide elements named
   so on any site, and a test checks it. The one exception is the Accept
   button's id `btn-give-cookie-consent`: the extension I still don't care
   about cookies clicks an element with that id (a selector of its
   `src/data/js/0_defaultClickHandler.js`), so its users get the notice
   accepted, while its `common.css` hides nothing by that id.
   Accept posts to `/demo/consent` and redirects back with the same
   `bwtidy_consent` cookie that bwtidy reads. Decline shows a message and a
   link to change the answer. It stores nothing. With consent or with
   `DEMO_COOKIE_NOTICE=0`, a plain HTML form offers Start demo and posts to
   `/demo/start`. The form carries a hidden `start_id`, a fresh
   `secrets.token_urlsafe(24)` at every render, and the page is
   `Cache-Control: no-store`, so a reload posts a new id. The two login
   cookies are SameSite=Strict, so they are set
   on a same-site navigation. Both POSTs answer 403 for a cross-site
   request. A start without consent also gets 403 when the notice is on.
2. `POST /demo/start` reads its body itself (more than 1 KiB answers 413)
   and takes the form's `start_id` from it, `[A-Za-z0-9_-]{16,64}`. The
   wrapper keeps each id in RAM with the asyncio task that runs one start
   and the moment it finished. A post whose id is held joins that start and
   gets the same answer, built from the start's outcome: the 303 to `/`
   with both cookies, or the 303 of the note. It never ends the demo of the
   browser's routing cookie, so a second click, a double click or a reload
   while a start runs takes no second vault, starts no second worker and
   counts no second start. Only a new id first ends the demo of the
   browser's routing cookie, if it has a live one, as End demo does. A post
   without a valid id, from a page rendered before this version, starts a
   demo of its own, as before. The task is awaited shielded, so a browser
   that drops its first post does not cancel the start. An id is forgotten
   120 seconds after its start finished and at most 1000 ids are held (the
   oldest finished ones go first, and a table full of running starts
   answers the `failed` note). The table is pruned when a start comes in,
   so it needs no timer. The start hands out a warm session when one is
   ready or being warmed (see Warm sessions below), and skips to step 3.6.
   Otherwise it asks the controller for a
   ready vault (`POST /take` with the controller token): its server
   (`https://vaultwarden`), its email and its master password. The password
   never leaves the `demo` process: no page, no log, no cookie. A server
   other than `DEMO_SERVER` fails the start. A start from an uncounted
   browser counts nothing (see Usage stats, Leaving the operator out).
3. Then, in the gateway's process (`app.state.gateway`):
   1. `key = await account_key(server, email, settings.allowed_servers)`.
      `BWTIDY_ALLOWED_SERVERS` is `https://vaultwarden`, the only server.
   2. `worker = await gateway.open(key, create=True)`.
   3. `worker.send` `POST /api/bw-login` with `{server, email, password}`
      as JSON (its `content` is an async iterable of bytes). The answer's
      `loginId` goes into the header `X-Bwtidy-Login` of the next requests.
   4. Poll `GET /api/bw-login/output?after=N` with that header, N the
      answer's `next`, until `running` is false. Anything but `exitCode` 0
      fails the start.
   5. `POST /api/bw-login/finish` with the header unlocks the vault. Take
      the `bwtidy_session` cookie from its `Set-Cookie`.
   6. `token = gateway.issue(key, None)` is the `bwtidy_account` routing
      cookie.

   Every answer of `worker.send` is read and closed, so no socket stays
   open.
4. Answer 303 to `/` with both cookies: HttpOnly, SameSite=Strict, Path=/,
   Secure per `BWTIDY_SECURE_COOKIES`.
5. The frontend opens the grid as it does after any login, unchanged.

### Warm sessions

The wrapper runs steps 2 to 3.5 ahead of time for `DEMO_WARM` sessions
(default 1, 0 turns it off). So a click only issues the routing cookie, and a
start takes about a second instead of half a minute. A warm session is the
account key, the worker and the session cookie held in RAM. No browser
reaches its worker before the click. The gateway routes a browser only by a
routing cookie, and `gateway.issue` runs at the hand out.

A background task beside the hard maximum warms one session at a time while
fewer than `DEMO_WARM` are ready. It uses the same method as a click
(`Demo.prepare`), so a failed warming cleans up as a failed start does. A warm
session takes a free worker slot inside `DEMO_MAX` and never more. With every
slot taken the task warms nothing. After the controller's `free` or `full`
answer, a gateway cap or a failed login it waits 10 seconds. Each wait that
times out doubles the next delay up to 5 minutes. Stopping the worker of a
failed login leaves that wait in place.

Handing out a session or ending a demo wakes the task at once and resets the
delay to 10 seconds. So does the exit of a ready session's worker. These
events count even while the task is warming another session.
If the controller is still building the replacement vault, the task tries
again after 10 seconds even if every slot was taken for a long time.

A warm session is kept alive the way an open tab is. It gets a heartbeat
(`POST /api/session/heartbeat`) every 30 seconds and `GET /api/session` every
5 minutes, which counts as activity. A failed call drops the session and
stops its worker. The worker's exit hook cleans up as for any demo, and the
task warms another session.

A click takes the oldest ready warm session. Without one it waits for the
session being warmed, which only that click may claim. So two clicks never get
the same session. With neither it runs the steps above. The 45 minute maximum
and the start page's wait count from the click. On shutdown the lifespan
stops the warming and the warm workers end like every worker. The start sweep
deletes what a crash left.

A start that fails answers 303 to the start page with a note, and leaves no
account behind: the worker is stopped, its exit hook deletes the directory
and the Vaultwarden user (a start that got no worker releases the vault
itself). The query names one of three fixed notes, the page never shows a
text from the request:

| Query          | When                                                 | The note                                                  |
| -------------- | ---------------------------------------------------- | --------------------------------------------------------- |
| `?note=free`   | the controller has no vault ready yet (409)          | "No demo vault is free right now. Try again in a minute." |
| `?note=full`   | every vault handed out (503) or a gateway cap        | "The demo is full right now. Try again in a few minutes." |
| `?note=failed` | anything else: the controller, the worker, the login | "The demo could not start. Try again in a minute."        |

When you click Start demo, `start.js` disables the button and changes its
text to "Starting your demo". A spinner shows activity unless you prefer
reduced motion. A status line says the start takes about half a minute and
asks you to keep the tab open. The form posts as usual with or without
JavaScript.

The script keeps the time of the first click in the tab's `sessionStorage`.
On the `full` or `free` note it counts down 20 seconds and submits the new
form with its fresh start id. That gives at most three automatic retries a
minute per tab, below the edge's default of six starts a minute per address.
A hidden tab pauses the countdown. Stop trying cancels it and clears the
stored time.

The script adds the hidden field `retry=1` for an automatic retry or a click
during the countdown. The wrapper counts no refusal on a retry. The first
click and a click after Stop trying send no retry field. When posts share a
start id, only the first post decides whether the start counts as a retry.

Retries stop 15 minutes after the first click, including time in a hidden
tab. The page then asks you to try again in a few minutes. The `failed`
note never retries. Without a click in this tab or with storage blocked,
the note leaves it to you to try again.

The Start demo button is larger than the other buttons and pulses briefly to
draw the eye. The first pulse comes about 4 seconds after the page loads and
then one every 8 seconds. It never pulses with reduced motion or while a start
runs.

Below the button the start page shows the demo's usage (see Usage stats).

`GET /` and `GET /index.html` without a routing cookie of a live demo
account answer 303 to `/demo`, so a visitor whose demo ended lands on the
start page, never on the account form.

## Refused routes

An outer middleware of the wrapper (`app.add_middleware` after
`create_gateway_app`, so it runs before the gateway's proxy) answers these
from the browser with 403 and the plain text `The demo logs you in itself.
Start a new demo at /demo.`:

- `POST /gateway/account`: only `/demo/start` routes a browser.
- Every method on `/api/bw-login` and below it (`POST /api/bw-login`, `POST
  /api/bw-login/input`, `POST /api/bw-login/finish`, the output and the
  cancel): only the wrapper logs in, in process, never through the proxy.
- `POST /api/session` (the unlock): the visitor has no password to type,
  and a working unlock form would be a credential field.
- `POST /api/backups/earlier-password` and `POST
  /api/backups/earlier-password/skip`: a demo vault's master password never
  changes, and the visitor has no earlier one to type.
- `POST /api/bw-logout` (every method).
- `POST /api/account/delete` (Delete my account, `api/account.py`, every
  method): the end of the demo deletes the account anyway. `POST
  /api/account/delete-data` stays.

`POST /api/session/heartbeat` and `DELETE /api/session` (Lock) stay: Lock
ends the session, and with it the demo.

The middleware compares the path with its empty and dot segments resolved
and without a trailing slash: the proxy forwards the raw path and httpx
resolves its dot segments, so `/api/./bw-login` would reach the worker as
`/api/bw-login`. The percent-encoded spellings are decoded by the server
before the middleware sees them.

`DELETE /gateway/account` (Switch account, and the end of Delete all data)
becomes End demo: the wrapper stops the account's worker
(`gateway.workers.stop`), which runs the cleanup below, and answers 204 with
the routing cookie and the session cookie cleared, as the gateway would.

`POST /api/mcp/token` is capped by rewriting, never refused: the wrapper
reads its small JSON body (more than 4 KiB answers 413) and passes it on
with `days` 1 when it asks for more, for no expiry (`null`), or leaves
`days` out (bwtidy's default is 90 days). An empty body becomes `{"days":
1}`. A JSON object is written anew, so the worker parses exactly what was
checked. Anything else (not an object, `days` 0 or not a number) goes on as
it is, and the worker refuses it. The answer's `expiresAt` shows the real
expiry. MCP itself works for the visitor's vault only, as in bwtidy: the
token names the account.

## Banner

The wrapper's router serves `/` and `/index.html` itself (a router wins over
the static files), with `Cache-Control: no-store`. It reads
`settings.static_dir/index.html` once at the start (a missing file or one
without `<body>` fails the start) and inserts a banner
(`bwtidy_demo/templates/banner.html`) right after `<body>`: "Demo: your vault is
deleted when the session ends. Never enter your own details." with an End
demo button (a form that POSTs to `/demo/end`, which does what `DELETE
/gateway/account` does and answers 303 to `/demo`). Its head gets the robots
meta tag and the activity script of [Usage stats](#usage-stats).

The frontend's shell (the outer `Box` of `App.tsx`) is `100vh` high, and a
`vh` height ignores its parent, so shrinking `#root` alone would cut off the
bottom of the grid. The inserted style makes the body a flex column of the
window's height. The banner sits in normal flow above `#root` and takes the
height its text needs. Its text wraps in a narrow window and End demo moves
under it (WCAG 1.4.10, reflow). `#root` takes the rest of the column, and
`#root > div` drops the shell's height with `height: auto !important` (the
`!important` wins over the class MUI generates) and fills `#root` instead. So
the whole app fits below the banner without a second scroll bar.
`demo/tests/test_banner_reflow.py` checks this in Chromium at 320 pixels and in
a wide window. A demo e2e test checks that the grid's last row and the page's
bottom edge are visible. The banner is outside React's root, so it stays
through every page of the app.

## Docs note

The general docs stay free of demo text. The demo image serves the same
prebuilt site at `/docs/` (`BWTIDY_DOCS_DIR`), and the wrapper's middleware
adds the demo's note to the HTML of every `GET /docs/...` answer with status
200 (`bwtidy_demo/templates/docs_note.html`), right after the opening tag of
the theme's `md-content__inner` article (right after `<body>` if a page has
none). It says that every visitor gets a fresh sample vault, deleted when the
session ends (`DEMO_SESSION_MAX` at most, the idle timeout idle), and that
where a tutorial says to log in the reader uses Start demo. Its inline style
copies the colors of the site's own banner (`overrides/main.html`). On
`tutorial/mcp/` it also names the MCP address and that a token lives at most
1 day: `https://DEMO_HOST/mcp` when `DEMO_SECURE_COOKIES` is on (the host from
`BWTIDY_MCP_HOSTS`, which compose fills from `DEMO_HOST`), else
`http://` and the request's own `Host`, which is `localhost:PORT` as the
visitor reached it. Assets and other types stay untouched, and the answer is
`no-store` with conditional headers dropped, so the note never goes stale.

This is done at request time, not in `demo/Dockerfile`, because the MCP
address depends on the host and the port of a running stack, which no build
knows. One mechanism then serves every page, and it needs only a stable anchor
(the article class or `<body>`) in the site's HTML, not a copy of the site that
a build step must keep in step with the theme.

## End and cleanup

A demo ends when its session ends: the idle or heartbeat timeout, Lock, End
demo, MCP's `end_session` or `log_out_of_bitwarden`, or the hard maximum.
The worker then exits (`BWTIDY_EXIT_AFTER_SESSION`), and the gateway awaits
`on_worker_exit` after its own cleanup. The wrapper's hook:

1. Under `gateway.lock(key)`, and only while no worker runs in the
   directory (`gateway.workers.at(path)` is None), deletes the account the
   way `Gateway.delete_on_request` does: `gateway.accounts.delete(path,
   force=True)`, which also removes its backups directory, then
   `gateway.forget_key(key)`. The hook runs outside the gateway's own lock,
   so it can take it. A backups directory whose account directory is gone
   already goes too.
2. Tells the controller to delete the Vaultwarden user (`POST /release`). A
   502 (Vaultwarden refused) or no answer is tried again after 1, 2, 4 and 8
   seconds, then given up with an error in the log. Any other refusal is
   logged and not tried again.

The cleanup is idempotent: it releases each email once, however often the
hook, End demo, the hard maximum or a failed start call it, and deleting a
directory that is gone does nothing. End demo awaits it, so its answer comes
once the account is gone.

The hard maximum: the wrapper notes each demo's start once its login
succeeded, checks every 10 seconds and stops the worker
(`gateway.workers.stop`) of a demo older than `DEMO_SESSION_MAX`, whatever
the activity. The cleanup then runs through the hook like any other end.

At its start, before the gateway's own start, the wrapper deletes every
account directory left from before (they are all demo accounts), the ones a
create left under their temporary name and the backups directories without
an account, and asks the controller to delete the users of those in
`demo.bwtidy.test`. When the gateway stops, it stops every worker and their
hooks clean up. A gateway restart never leaves a vault behind.

### The wrapper's settings

The wrapper (`bwtidy_demo.gateway`, `bwtidy-demo-gateway`) reads the
gateway's own settings (`GatewaySettings.from_env`) and these. A missing or
unusable one stops it at the start with a message naming it:

| Setting               | Default               | What                                                                           |
| --------------------- | --------------------- | ------------------------------------------------------------------------------ |
| `DEMO_CONTROLLER_URL` | none, required        | the controller's API, such as `http://controller:8100`                         |
| `DEMO_SECRETS`        | `/secrets`            | the secrets volume, its `controller-token` must be readable and not empty      |
| `DEMO_SERVER`         | `https://vaultwarden` | the demo's Vaultwarden. `BWTIDY_ALLOWED_SERVERS` must hold it and nothing else |
| `DEMO_SESSION_MAX`    | `2700`                | the hard maximum of a demo, in seconds                                         |
| `DEMO_STATS_DEMOS`    | `30`                  | the ended demos the Usage section's active time covers, a whole number to 1000 |
| `DEMO_WARM`           | `1`                   | the sessions kept logged in ahead of time inside `DEMO_MAX`, 0 to 6            |
| `DEMO_UNCOUNTED_KEY`  | empty                 | the key that leaves a browser out of the usage stats, empty for none           |

`BWTIDY_STATIC_DIR` is required too: the banner is inserted into its
`index.html`. The secrets volume's variable is `DEMO_SECRETS`, the name
`init` and the controller read.

## Controller

The controller (`bwtidy_demo.controller`, `bwtidy-demo-controller`) keeps
`DEMO_POOL_READY` vaults ready, hands one out per start and deletes the
users of ended demos. A `DEMO_POOL_READY` above `DEMO_MAX` counts as
`DEMO_MAX`. It never holds more than `DEMO_MAX` vaults ready plus handed
out, and builds one vault at a time: each costs a bw process and
Vaultwarden's KDF, and its requests count against Vaultwarden's rate limit
for unauthenticated requests. Vaultwarden's data is temporary, so the pool
starts empty and fills at every start.

- A new vault: the controller draws an id, four words from `bw generate
  --passphrase --words 4 --separator -`, and makes the email
  `ID@demo.bwtidy.test` and a random master password. It registers the
  account (`bwtidy_demo.vaultwarden`) through Vaultwarden's two-step registration
  (`/identity/accounts/register/send-verification-email`, which answers the
  token itself without SMTP, then `/identity/accounts/register/finish`),
  with the client-side crypto a Bitwarden client does: the master key from
  the password with the server's KDF, the master password hash, the
  encrypted user key and the key pair. It then seeds the vault with bw in a
  fresh `BITWARDENCLI_APPDATA_DIR` of its own, trusting the stack's CA
  through `NODE_EXTRA_CA_CERTS`: `bw config server`, `bw login
  --passwordenv`, `bw unlock --raw`, `bw import bitwardenjson` of the
  fixture (`dev/fixture-personal.json`, its path in `DEMO_FIXTURE`) and `bw
  sync`. Then it adds what `dev/fixture-personal-extras.json` (its path in
  `DEMO_FIXTURE_EXTRAS`) lists, as the dev vault's `seed` does: `bw create
  attachment` of each file (from the directory in `DEMO_ATTACHMENTS`) on the
  item of that exact name, `bw delete item` (to the trash, never
  `--permanent`) of each trash item, and a last `bw sync`. It deletes that
  directory at the end. An item that is not there fails the seed like a
  failed bw step. The password and the session key go to bw in its
  environment, never in its arguments, and bw's output is never logged.
- A vault that fails to register or seed is deleted through the admin API,
  and its id stays in the ledger. The next build waits a backoff (10
  seconds, doubled after each failure up to 5 minutes), so a broken step
  neither loops fast nor leaves a user behind.
- The ledger: a file on a persistent volume (`DEMO_LEDGER`, by default
  `/ledger/ids`) holds every id ever drawn, one per line. A drawn id already
  in it is drawn again, so an id is never reused, not even after a restart
  that emptied Vaultwarden. A new id is appended and synced to disk before
  it is used. bw writes noise on stderr without a server, so only its
  stdout counts, and an answer that is not four or more lowercase words is
  drawn again.
- Handing out: a ready vault goes to exactly one start and leaves the pool,
  then the controller makes a new one in the background.
- Deleting a user: through Vaultwarden's admin API. `POST /admin` with the
  token as a form field sets the `VW_ADMIN` cookie, which the controller
  keeps and reuses until it is refused: the admin login allows a burst of 3
  per 300 seconds. `GET /admin/users/by-mail/EMAIL` finds the user's UUID,
  `POST /admin/users/UUID/delete` (with `Content-Type: application/json`)
  deletes it. A user that is not there counts as deleted.
- Its HTTP API listens on `back` only, port 8100, and needs
  `Authorization: Bearer TOKEN`, the controller token from the secrets
  volume, on every request (compared in constant time, an unknown path gets
  401 too, and there are no docs pages). It never answers a password but to
  the start that takes the vault. No log line holds a password or a token:
  the logs name ids and counts.

| Route           | Body      | Answer                                                                                                                                                                        |
| --------------- | --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `POST /take`    |           | `{server, email, password}` of a ready vault, now taken. 409 with a text when none is ready yet, 503 with a text when `DEMO_MAX` vaults are handed out                        |
| `POST /release` | `{email}` | 204 once the user is deleted and forgotten. 400 for an email outside `demo.bwtidy.test`. 502 when Vaultwarden refused: the vault stays taken and the caller releases it again |
| `GET /status`   |           | `{ready, taken, building, failed, max}`, counts only, `failed` since the start, `max` is `DEMO_MAX`                                                                           |

A release of a user the controller does not know (one from before a
restart) deletes it all the same, which is what the wrapper's cleanup at its
start needs.

Its settings: `DEMO_POOL_READY`, `DEMO_MAX`, `DEMO_FIXTURE`,
`DEMO_FIXTURE_EXTRAS` and `DEMO_ATTACHMENTS` (the last three required),
`DEMO_LEDGER`, `DEMO_SECRETS` (by default `/secrets`) and `DEMO_SERVER` (by
default `https://vaultwarden`).

The controller handles vault data (every vault it builds goes through its
bw), and nothing it does needs root. It runs as the system user
`controller` of the demo image, uid and gid 10100 (`user: "10100:10100"` in
`compose.demo.yaml`). The number is fixed, so `init` can set the owners
before the controller starts. It lies below bwtidy's accounts
(`BWTIDY_UID_BASE`, 70000 and up) and is none of the ids the nginx and
Vaultwarden images use. The user's home is `/tmp`, a tmpfs, and every bw
call gets a `HOME` and a `BITWARDENCLI_APPDATA_DIR` of its own in there.

The controller reads the secrets through its group (see Secrets) and owns
the ledger. The image's `/ledger` is owned by the controller with mode 0700,
so a new `ledger` volume gets that owner when Docker fills it from the image.
A volume an older demo made is owned by root. `init` mounts it too and at
every start gives the controller what root owns in it, so an existing host
needs no manual step: each file and directory there owned by root gets the
mode 0600 (a directory 0700) and then the controller's uid and gid. A
symlink is never followed. A volume the controller owns already is left as
it is, since what it holds is the controller's own.

## Secrets

`init` (`bwtidy_demo.init`, `bwtidy-demo-init`) writes into the `secrets`
volume (`DEMO_SECRETS`, by default `/secrets`), each file in one rename. Every
file is owned by root, and its group and mode let exactly its readers in:

| File                      | Group      | Mode | Read by                              | What                                                                   |
| ------------------------- | ---------- | ---- | ------------------------------------ | ---------------------------------------------------------------------- |
| `vaultwarden-admin-token` | controller | 0640 | Vaultwarden, the controller          | Vaultwarden's `ADMIN_TOKEN_FILE`, the controller deletes users with it |
| `controller-token`        | controller | 0640 | the controller, the wrapper          | the controller's API token                                             |
| `vaultwarden.key`         | root       | 0600 | Vaultwarden                          | the server's TLS key                                                   |
| `vaultwarden.crt`         | root       | 0644 | Vaultwarden (public)                 | the server certificate for the name `vaultwarden`, then the CA         |
| `ca.crt`                  | root       | 0644 | the controller, the workers (public) | the self-signed CA (`NODE_EXTRA_CA_CERTS`, bw refuses plain http)      |

Vaultwarden runs as root without capabilities, so it has no `DAC_OVERRIDE`
and reads the admin token and the key as their owner. The controller reads
the two tokens as a member of the group `controller` (gid 10100). The
wrapper runs as root and reads its token as the owner. The workers run as
their accounts' uids, outside the group, so they read neither token and
only the certificates. A file is written with mode 0600 and gets its group
and its mode once it is in place. `init` sets the owner, the group and the
mode of every file at every start, also on a volume it keeps, so a volume an
older demo wrote gets them too.

The CA's key is never written: it signs the server certificate and is gone,
so nothing can sign another certificate the stack trusts. Both certificates
carry the extensions a strict verifier asks for (Python's
`VERIFY_X509_STRICT`, on by default, and Node). The directory is 0755.

A volume that holds all five files already is left as it is. compose runs
`init` again at every `up`, also an `up` that only changes a setting and
leaves Vaultwarden running, and Vaultwarden reads its certificate and its
admin token only when it starts: new secrets under a running Vaultwarden
would cut the controller and the workers off from it. A volume that lacks a
file (the first start, or a write that was cut off: the server certificate
is written last) gets all five anew. For new secrets, stop the stack and
remove the volume (`docker volume rm PROJECT_secrets`, `PROJECT` being
`bwtidy-demo` unless `-p` names another), never `down --volumes`, which
removes the ledger and the usage stats too.

No secret ever leaves the stack, and none comes from outside: nothing is
configured by hand and nothing is shown. The tokens are readable by root
and the controller only. The certificates are readable by everyone, as the
workers run as the accounts' uids. The edge mounts no secret.

Vaultwarden's data is temporary (a tmpfs of `DEMO_VAULTWARDEN_DATA_SIZE`,
256 MB by default): a restart starts it empty. The account directories are a
tmpfs too (`DEMO_ACCOUNTS_SIZE`, 512 MB by default), and the wrapper deletes
what it finds at its start. Both sizes are all the visitors together can
fill. The id ledger, the secrets and the usage stats are the three volumes
that stay.

A restart of the controller alone forgets its ready vaults while Vaultwarden
keeps their users, unused, until Vaultwarden restarts. Restart the stack
(`up --force-recreate`), never the controller by itself.

## Vaultwarden settings

| Setting                                                                    | Value                                              | Why                                                                    |
| -------------------------------------------------------------------------- | -------------------------------------------------- | ---------------------------------------------------------------------- |
| `SIGNUPS_ALLOWED`                                                          | `true`                                             | the controller registers, it is never reachable from outside           |
| SMTP                                                                       | none                                               | the registration answers its token without mail                        |
| `WEB_VAULT_ENABLED`                                                        | `false`                                            | nobody uses it                                                         |
| `SENDS_ALLOWED`                                                            | `false`                                            | nothing to share                                                       |
| `EMERGENCY_ACCESS_ALLOWED`                                                 | `false`                                            |                                                                        |
| `INVITATIONS_ALLOWED`                                                      | `false`                                            |                                                                        |
| `ORG_CREATION_USERS`                                                       | `none`                                             | the fixture has no organizations                                       |
| `PASSWORD_HINTS_ALLOWED`                                                   | `false`                                            |                                                                        |
| `SHOW_PASSWORD_HINT`                                                       | `false`                                            |                                                                        |
| `ICON_SERVICE`                                                             | `internal`                                         | no request leaves the stack                                            |
| `DISABLE_ICON_DOWNLOAD`                                                    | `true`                                             | no request leaves the stack                                            |
| `PUSH_ENABLED`                                                             | `false`                                            | no request leaves the stack                                            |
| `USER_ATTACHMENT_LIMIT`                                                    | small (in KB)                                      | a visitor cannot fill the disk                                         |
| `USER_SEND_LIMIT`                                                          | small (in KB)                                      | the same, should sends ever be on                                      |
| `ADMIN_TOKEN_FILE`                                                         | the token in the secrets volume                    | the controller's user deletion                                         |
| `DOMAIN`                                                                   | `https://vaultwarden`                              | the name the workers use                                               |
| `ROCKET_PORT`, `ROCKET_TLS`                                                | 443, the certificate and key in the secrets volume | bw refuses plain http                                                  |
| `LOGIN_RATELIMIT_SECONDS`, `LOGIN_RATELIMIT_MAX_BURST`                     | 1, 1000                                            | every login comes from one address, the `demo` container               |
| `UNAUTHENTICATED_RATELIMIT_SECONDS`, `UNAUTHENTICATED_RATELIMIT_MAX_BURST` | 1, 1000                                            | the registrations and bw's prelogin count here, all from two addresses |
| `ADMIN_RATELIMIT_MAX_BURST`                                                | 30                                                 | a controller that restarts a few times still logs in                   |

Vaultwarden's limits count per address, and all its requests come from the
`demo` and `controller` containers, so its defaults (a burst of 10 logins,
then one per minute) would stop the pool and the starts for everyone at
once. The edge limits each visitor's address instead (see Limits and
timeouts).

Never save settings in Vaultwarden's admin page: it writes
`data/config.json`, which overrides the environment.

## Two guarantees against a real account

A visitor must never type the details of their real Bitwarden account into
the demo. Two independent guarantees hold, so either alone is enough:

1. No credential fields and refused login routes. The demo logs the visitor
   in itself, the start page has one button, and every route that takes a
   server, an email or a password from the browser answers 403 (see Refused
   routes). A visitor whose demo ended is sent to the start page.
2. No internet route from bwtidy. The `demo` container is on internal
   networks only, and `BWTIDY_ALLOWED_SERVERS` holds only
   `https://vaultwarden`. Even a bug that let a login through could not
   reach a real server.

## Limits and timeouts

The defaults, kept after measuring (Memory):

| Limit                        | Default                                      | Setting                                                                  |
| ---------------------------- | -------------------------------------------- | ------------------------------------------------------------------------ |
| vaults ready in the pool     | 4                                            | `DEMO_POOL_READY` (controller)                                           |
| vaults ready plus handed out | 6                                            | `DEMO_MAX` (controller)                                                  |
| visitors at once             | 6                                            | `BWTIDY_MAX_WORKERS=6`                                                   |
| warm sessions                | 1, inside the 6 visitors                     | `DEMO_WARM=1` (the wrapper)                                              |
| starts in flight             | 2                                            | `BWTIDY_MAX_PENDING=2` (a start's directory is pending until its unlock) |
| idle session end             | 15 minutes                                   | `BWTIDY_SESSION_IDLE_TIMEOUT=900` (seconds)                              |
| closed tab                   | 2 minutes                                    | `BWTIDY_HEARTBEAT_TIMEOUT`, bwtidy's default 120                         |
| a session at most            | 45 minutes                                   | `DEMO_SESSION_MAX=2700` (seconds, the wrapper)                           |
| MCP token lifetime           | 1 day                                        | the wrapper's rewrite of `POST /api/mcp/token`                           |
| `POST /demo/start`           | per address: a burst of 5, then 6 a minute   | `DEMO_START_BURST`, `DEMO_START_RATE` (the edge)                         |
| `/mcp`                       | per address: a burst of 40, then 10 a second | `DEMO_MCP_BURST`, `DEMO_MCP_RATE` (the edge)                             |
| a request body               | 1 MB, 1 kB for a start                       | the edge's `client_max_body_size`                                        |

Every service also has a memory and a process limit, set in
`compose.demo.yaml` (`mem_limit`, with `memswap_limit` equal to it so a
container cannot swap past its limit, and `pids_limit`). A public demo shares
its host with other services, so a visitor cannot be allowed to take all of
its memory or start processes until it slows. The defaults rest on the
visitor limits above and the measures of Memory, each with about 25 percent
headroom, rounded up. The arithmetic stands in a comment above each limit in
the compose file.

| Service     | Memory (`DEMO_MEM_...`)     | Processes (`DEMO_PIDS_...`) | Why                                                                            |
| ----------- | --------------------------- | --------------------------- | ------------------------------------------------------------------------------ |
| init        | `DEMO_MEM_INIT` 128m        | `DEMO_PIDS_INIT` 64         | a Python process that writes a few files and exits                             |
| vaultwarden | `DEMO_MEM_VAULTWARDEN` 384m | `DEMO_PIDS_VAULTWARDEN` 64  | 25 MiB peak plus a full data tmpfs (256m), 42 processes                        |
| controller  | `DEMO_MEM_CONTROLLER` 320m  | `DEMO_PIDS_CONTROLLER` 32   | the 226 MiB peak while it builds a vault, 16 processes                         |
| demo        | `DEMO_MEM_DEMO` 2700m       | `DEMO_PIDS_DEMO` 128        | 6 visitors, 2 starts in flight and a full accounts tmpfs (512m), 101 processes |
| edge        | `DEMO_MEM_EDGE` 32m         | `DEMO_PIDS_EDGE` 32         | 13 MiB peak, 14 processes                                                      |

The Memory budget says which limit covers which row: the visitors, the
gateway, the starts in flight and the accounts tmpfs are the demo's, the
Vaultwarden row and the data tmpfs are Vaultwarden's, the controller's peak is
the controller's and the idle row is each service's own.

An operator who raises `DEMO_MAX` raises the demo's limits too, per added
visitor: 275 MiB in `DEMO_MEM_DEMO` (220 MiB, plus 25 percent), 20 in
`DEMO_PIDS_DEMO` (about 15 measured, plus 25 percent) and 5 MiB in
`DEMO_MEM_VAULTWARDEN`. One who raises a tmpfs size adds 1.25 MiB per MiB to the
limit of the service that owns it: `DEMO_ACCOUNTS_SIZE` to `DEMO_MEM_DEMO`,
`DEMO_VAULTWARDEN_DATA_SIZE` to `DEMO_MEM_VAULTWARDEN`. The pages of a tmpfs
count against the memory of the container that writes them.

A container that hits a limit fails in a way that is easy to miss, so look for
it when the demo misbehaves. Out of memory: the kernel kills a process or the
container, and `docker inspect -f '{{.State.OOMKilled}}' CONTAINER` says
`true` for the container itself. Out of processes: forks fail with errors
such as "Resource temporarily unavailable" in the container's log, and
`docker exec CONTAINER cat /sys/fs/cgroup/pids.current` is at the limit.
Raise the matching variable of the table, never past what the Memory budget
allows for the host.

A start refused by a cap (429 from the gateway) or by the edge's rate limit
gets the start page with "The demo is full right now. Try again in a few
minutes." Any other request past a limit of the edge gets 429.

`DEMO_MAX` sets both the controller's limit and `BWTIDY_MAX_WORKERS`, so a
vault that is handed out always finds a free worker.

## The edge

nginx, configured by `demo/edge/default.conf.template`: the image fills in
the rates, the bursts and the port from the container's environment when it
starts. `demo/edge/15-trusted-proxies.sh` runs before that and writes the
real-ip config (Behind a reverse proxy). It
proxies everything to `demo:8000` with the `Host` header the browser sent
(the cookies, the redirects and MCP's host check go by it), and applies the
limits above with `limit_req`, keyed by the client's address. The answers of
`/mcp` are not buffered and may stay open for an hour, as MCP over streamable
HTTP answers with a stream of events. bwtidy uses no WebSocket.
The demo's gateway sets bwtidy's browser headers on every answer
(`bwtidy.gateway.headers`, added once more around the wrapper's middleware so
its own answers carry them). The edge hides those three and sets them itself
on every answer, its own included (robots.txt, a limit, an error page):
`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` and the
`Content-Security-Policy` of the demo, or
`default-src 'none'; frame-ancestors 'none'` when the answer is the edge's
own. So the start page, the banner and the note in the docs hold no inline
script.
The edge keeps no access log (`access_log off`): the usage stats count what
the demo needs to know without an address or a path of anyone's. Its error log
stays.

A request to `/mcp` is buffered so that the edge reads its whole body before
the demo answers. Unbuffered, the edge would close a kept-alive connection
after an answer that came before the body (such as a 401 without a token).
The client's next request on that connection would then get no answer.

The template and the script are built into the edge's own image
(`demo/edge/Dockerfile`, from nginx), not mounted from the checkout, so a
change to them takes a new build of the edge (`up -d --build`). The image sets
their modes itself, 0644 for the template and 0755 for the script, owned by
root. It also creates the template's directory `/etc/nginx/templates` with
mode 0755 before it copies the template in: the nginx image has no such
directory, and one that the copy creates gets a mode that depends on the
BuildKit version (a current one gives it the file's 0644, so nginx could not
look into it). The edge drops every capability but the four it needs, so its
root has no `CAP_DAC_OVERRIDE` and reads only what a file's mode lets it: a
mounted file of a checkout made with umask 077 (mode 0600, owned by the user
on the host) would stop the edge at its start. The container stays read-only,
so neither file can change while it runs.

The edge asks crawlers and bots to stay away: `GET /robots.txt` answers
`User-agent: *` and `Disallow: /`, every answer carries `X-Robots-Tag: noindex,
nofollow, noarchive` (error pages too), and the start page and the frontend
index hold a robots meta tag with `noindex, nofollow`. It is only a request,
not all bots listen. A crawler that follows the rules neither indexes the demo
nor inflates its stats, and one that only follows links never takes a vault,
as a start needs a POST.

Behind a reverse proxy the edge sees the proxy's address for every visitor.
Name the proxy in `DEMO_TRUSTED_PROXIES` and the limits count the visitor
(Behind a reverse proxy).

## Behind a reverse proxy

Settings for an edge that sits behind a proxy with TLS:

- `DEMO_TRUSTED_PROXIES`: a space separated list of addresses or CIDRs,
  empty by default. For each entry the edge gets a `set_real_ip_from`, plus
  `real_ip_header X-Forwarded-For` and `real_ip_recursive on`, so the limits
  count the visitor the proxy names. The entry is the address the edge sees
  the proxy from, not the visitor's. `15-trusted-proxies.sh` writes
  `/etc/nginx/conf.d/00-real-ip.conf` when the container starts. With the
  list empty it writes nothing and the edge never believes
  `X-Forwarded-For`, so a visitor cannot pick the address the limits count.
  The proxy must set the header itself (Caddy's `reverse_proxy` and nginx's
  `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for` do).
- `DEMO_EDGE_PORT`: the port nginx listens on inside the edge, `80` by
  default. The published port stays `DEMO_BIND:DEMO_PORT` and maps to it. Set
  it when something else already uses 80 in the edge's network namespace
  (a sidecar), or when the proxy expects another port.
- `DEMO_SECURE_COOKIES=1` and `DEMO_HOST` set to the public host name or
  address, as in On a VPS.

The sidecar pattern: a VPN or tunnel container carries the edge's network,
so the stack publishes no port and the proxy reaches the edge through the
tunnel. An override file for `compose.demo.yaml`:

```yaml
services:
  sidecar:
    # the VPN client image of your choice, with its own settings
    image: busybox:1.37
    command: ["sleep", "infinity"]
    networks:
      - front
      - public
    read_only: true
    tmpfs:
      - /tmp
      - /run
    cap_drop:
      - ALL
    cap_add:
      - NET_ADMIN
    security_opt:
      - no-new-privileges:true

  edge:
    network_mode: service:sidecar
    ports: !reset []
    networks: !reset {}
    depends_on:
      sidecar:
        condition: service_started
```

The sidecar joins `front` (where the demo is) and `public` (the route out for
the tunnel), and the edge shares its network namespace, so nginx reaches
`demo:8000` through the sidecar's networks.

The sidecar gets the fewest privileges, as the other containers do. A VPN
client needs `NET_ADMIN` for its tunnel and its routes. Add only the
capabilities its own docs ask for. Most clients also need the device
`/dev/net/tun` (`devices: [/dev/net/tun]`). The root file system is
read-only with a tmpfs for what the client writes while it runs. A client
that keeps state (its keys, its login) needs a volume for that directory, and
one that cannot run read-only at all goes without `read_only`.
`no-new-privileges` keeps a process in it from gaining privileges through a
setuid binary.

Run both files:

```sh
docker compose -f compose.demo.yaml -f sidecar.yaml up -d
```

Set `DEMO_EDGE_PORT` to the port the tunnel forwards to, and
`DEMO_TRUSTED_PROXIES` to the proxy's address as the edge sees it (the tunnel
address of the proxy). `demo/tests/files/sidecar-override.yaml` is this
override with the stand-in, and a test checks that `docker compose config`
accepts it and that the sidecar keeps the privileges above.

## Limit the way out

`back` and `front` have no route out of the host, but `public` has one. From
the edge (or the sidecar of Behind a reverse proxy, which the edge shares) a
connection could reach the host's own services, the local network and the
internet. `scripts/demo-egress` lets `public` reach only what its mode needs.
It runs as root on the host, not in any image. It needs Python 3 and
iptables alone, so the file works on a host without a checkout.

It finds the network by its bridge. Docker names a bridge `br-` and a random
id, a new one for every new network, so `compose.demo.yaml` fixes the name
with `DEMO_PUBLIC_BRIDGE` (`br-bwtidy-demo` by default, at most 15
characters).

The modes:

- `none`, for the edge alone on `public`: only the answers of connections
  that came in leave the network. The edge answers on its published port and
  Docker's resolver answers the name `demo` inside the container, so it needs
  no connection of its own.
- `vpn`, for a VPN sidecar on `public`: nothing to an address outside the
  public internet, then UDP to any port and TCP to 80, 443 and 53. The ranges
  it drops are "this network", the private ranges of RFC 1918, the shared
  address space of RFC 6598 (which tailnets use), loopback, link-local,
  multicast and the reserved range.

Mode `vpn` fits a client like Tailscale: WireGuard over UDP to its peers'
public addresses on any port, STUN on UDP 3478 and its servers over TCP 443
and 80. What it leaves open is that UDP and TCP 443 (and 80 and 53) to any
public address. A process that takes over the sidecar or the edge can still
talk to the internet that way, never to the host or the local network.

In both modes nothing reaches the host itself (any of its addresses, its
public one too) apart from those answers. A client whose DNS stays in its
own network namespace needs no more. Another client, or a host whose
resolver is on the local network, needs `--allow-dns ADDRESS` with the
resolver's address: UDP and TCP 53 to it pass before any drop, also to the
host when the address is one of the host's own.

It writes two chains of its own, named after the bridge. Docker checks its
chain `DOCKER-USER` first for traffic it forwards and never flushes it, so
`BWTIDY-FWD-NAME` is jumped to from there. Traffic to the host's own
addresses goes through `INPUT` instead, which Docker leaves alone, so
`BWTIDY-IN-NAME` is jumped to from `INPUT`. Each jump is the first rule of
its chain and matches `-i NAME`. What passes returns to the rules after the
jump, so the script never opens what Docker or the host's firewall closes.
It needs Docker's iptables firewall (the default), which makes
`DOCKER-USER`.

The commands:

```sh
scripts/demo-egress print --bridge br-bwtidy-demo --mode vpn
sudo scripts/demo-egress apply --bridge br-bwtidy-demo --mode vpn --allow-dns 192.0.2.53
sudo scripts/demo-egress remove --bridge br-bwtidy-demo
```

`print` shows the iptables commands `apply` runs on a host without the
chains and runs none of them. `apply` flushes and fills its chains again and
keeps one jump each, so a second run changes nothing. While it runs a DROP
rule for the bridge sits first in `DOCKER-USER` and `INPUT`, so the network
is never open in between. A run that stops halfway leaves that rule and so
the network closed. `remove` deletes the jumps, that rule and the chains.
`apply` refuses a bridge name over 15 characters or with other characters
than letters, digits, dot, dash and underscore. It stops with the cause
when iptables is missing, when it does not run as root and when
`DOCKER-USER` does not exist yet (Docker has not started).

To run it at boot, install a copy that only root can change (root must not
run a file of a checkout that another user can write) and a oneshot unit
that runs after Docker:

```sh
sudo install -m 0755 scripts/demo-egress /usr/local/sbin/demo-egress
sudo systemctl edit --force --full bwtidy-demo-egress.service
sudo systemctl enable --now bwtidy-demo-egress.service
```

The unit:

```ini
[Unit]
Description=Limit what the bwtidy demo's public network can reach
After=docker.service
PartOf=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/demo-egress apply --bridge br-bwtidy-demo --mode vpn
ExecStop=/usr/local/sbin/demo-egress remove --bridge br-bwtidy-demo

[Install]
WantedBy=docker.service
```

`After` starts it once Docker has made `DOCKER-USER`. `PartOf` stops and
restarts it with Docker, and `WantedBy=docker.service` starts it whenever
Docker starts. Docker starts the stack's containers as it starts, so for the
moment until the unit has run the network is as open as without it. Use
`--mode none` without a sidecar, and the bridge name of `DEMO_PUBLIC_BRIDGE`
when you set one.

It covers IPv4 alone. `compose.demo.yaml` gives no network IPv6, and a
network with IPv6 needs the same rules in ip6tables.

## Testing

The demo's tests are in `demo/tests`, `scripts/ci` runs them:

```sh
cd demo && uv run --locked pytest -q
```

`test_init.py` checks the files of `init`, their owners, groups and modes
(with `os.chown` recorded, as the tests do not run as root), that a rerun
over files of root or of an older mode fixes them, the owners in the ledger
(symlinks untouched), that a second run
keeps a full set and writes a set that lacks a file anew, and that a strict
TLS client trusting the CA accepts the
server certificate for `vaultwarden` only. `test_controller.py` runs the
pool and the API with fakes for Vaultwarden and bw injected (the pool's
counts and limits, the ledger across a restart, failed builds, the token on
every route, `/status` and the log lines without a secret), and `BwCli`
against a fake `bw` script (the arguments, the environment and the
temporary directory).

`test_edge.py` renders the edge's config as the container does (an empty
`DEMO_TRUSTED_PROXIES` writes no real-ip config, a list writes one
`set_real_ip_from` each, `DEMO_EDGE_PORT` sets the listen port) and checks that
the sidecar override is valid compose.

`test_gateway.py` runs the wrapper with the gateway's fake worker approach:
a small script that answers the health, the bw-login sequence and an echo of
every other request, and writes each request it gets to a file in its
account directory. The controller is a mock transport. It checks that every
refused route, in every spelling (dot segments sent as a raw ASGI request,
since an HTTP client resolves them), answers 403 and reaches no worker,
that the routes the app needs still do, the redirects to `/demo`, the start
page, the start (both cookies, the login sequence, no password in a page, a
header or the log), the three notes, End demo and Switch account, the
release once and its retries, the hard maximum, the start sweep, the banner
and the MCP token rewrite.

The fake worker exits with `os._exit(0)` on SIGTERM without flushing a buffered
response or running HTTP cleanup. A regression closes the client of such a
response during the signal handler and checks that a broken pipe cannot leave
the worker alive.

`test_stats.py` runs the wrapper the same way with the usage stats on: the
events carry the vault id, a sample holds the demo's numbers and the
controller's counts, a visitor turned away counts under its reason,
`stats.json` holds no vault id or password and the database is read at most
once a minute, a failing read fails no visitor, the start page renders its
numbers and tables in the HTML, the static files are served and nothing else,
and the vendored uPlot files match the sums in `VENDORED.md`. The start page
test fixes the clock at midday and just after midnight UTC. Its operations
stay on the current UTC day while the hourly samples can span two days.

`bwtidy_demo.vaultwarden` registers and deletes the users. Its module
docstring says where in Vaultwarden's and the Bitwarden clients' source each
field and each step of the crypto comes from. Its tests check the crypto
with fixed inputs and the HTTP calls against a mock transport. One test
registers a real user on the dev stack's Vaultwarden (it has
`SIGNUPS_ALLOWED`) and logs bw in with it in the app container, in a state
directory of its own. It skips without `BWTIDY_DEV_STACK=1`, like the
backend's integration tests:

```sh
scripts/dev-vault up
cd demo && BWTIDY_DEV_STACK=1 uv run --locked pytest tests/test_vaultwarden.py -q
```

`BWTIDY_STACK` picks another stack. The test leaves its user behind (the dev
stack has no admin token), `scripts/dev-vault down` or `reset` removes it.
The admin API's user deletion is tested against the mock only.

### The stack test

`scripts/demo-stack test` proves the two guarantees on running containers.
It builds the normal image from the worktree, the demo image on top of it
(never on a published image, so a change to the demo is tested with the code
beside it and not with the last release) and the edge's image,
starts the stack on a free port of 127.0.0.1 (in a compose project, with
images and a public bridge named after the worktree, so several worktrees
never share one) and
runs `demo/tests/stack/test_demo_stack.py` against it. The deep tier of
`scripts/ci` runs this stack test. The fast demo tests skip the file without
`DEMO_STACK=1`. The normal image's build
renders the docs' diagrams on the Kroki server that `BWTIDY_KROKI_URL` of the
environment names, the Dockerfile's default when it is unset or empty
([Diagrams](release.md#diagrams)).

The three images share the name of the compose project
(`bwtidy-demo-WORKTREE`) and the tag names the role: `base` for the normal
image, `demo` and `edge`. A role in the tag keeps the images of a worktree
apart from those of a worktree whose name ends in a role, such as `demo-check`
and `demo-check-base`. Build, compose and `down` use these same names, and
`down` removes only the three images of its own worktree.

```sh
scripts/demo-stack test            # up, then the tests, about three minutes
scripts/demo-stack test -k edge    # pytest arguments pass through
scripts/demo-stack compose logs demo
scripts/demo-stack down            # stop it, remove its volumes and images
```

Through the edge, with a client that keeps cookies like a browser tab, it
checks:

- The networks: `back` and `front` are internal, only the edge is on
  `public` and only the edge publishes a port. From inside the `demo` and
  `controller` containers (also as a worker's uid) a TCP connection to
  Bitwarden's servers by name, to 1.1.1.1 and to 8.8.8.8 fails, while the
  one to `vaultwarden` succeeds. Vaultwarden reaches nothing outside
  either, and the edge reaches `demo` but neither Vaultwarden nor the
  controller, by name or by address.
- A visitor: `/` sends to `/demo`, the start page's only field is the hidden
  start id, the start answers both cookies, the session is unlocked on
  `https://vaultwarden` with a four word id, the grid and MCP's
  `list_items` (with a token capped to one day) list the fixture's items.
  The grid shows the attachments of `dev/fixture-personal-extras.json` on
  their items and none of its trash items.
- The trash check takes a vault from the pool and releases it even if the
  check fails. It runs `bw list items --trash` as the controller's user in
  the `demo` container and checks the exact names. Only those names leave
  the stack. Taking a vault can start a refill, so the controller needs its
  memory for the builder's copy of bw. The test checks for failed builds
  and reads `oom_kill` in the controller's `/sys/fs/cgroup/memory.events`
  before the one-vault test replaces the controller.
- The usage stats: `/demo/stats.json` shows the vault start, the grid and
  `list_items` without the vault's id. `bwtidy stats` in the `demo`
  container lists the grid. A dump of the stats database holds no password
  of the fixture and nothing shaped like a vault's password.
- Every refused route answers 403 with the wrapper's text, for a stranger
  and for a visitor, with a real server in the body and in other spellings
  of the path (sent raw). Afterwards the accounts root holds the one
  directory of the one visitor beside the warm session's, and no log names a
  real server.
- A second visitor gets another id, both are in the ledger. End demo and
  Switch account delete the account directory and the Vaultwarden user (asked
  through the admin API from the controller container), the ended demo's
  cookies and MCP token open nothing, and the pool refills. The accounts
  root and the controller's taken count always hold the `DEMO_WARM` warm
  sessions besides the visitors.
- The edge: a body of 2 MB gets 413, a burst on `/mcp` gets 429, a burst of
  starts gets the "full" note and takes no vault.
- The test restarts the stack with `DEMO_MAX=1` and one vault. A second
  visitor gets the "full" note until the first demo ends. After the second
  demo ends the wrapper warms another session.
- The controller's user: `docker inspect` names `10100:10100` and every
  process in the container runs as uid and gid 10100 (from `/proc`). The
  secrets have the owners, groups and modes of Secrets.
- An older volume: with the ledger and the secrets given to root (the
  secrets at 0600) by a container of their own, the stack made anew fixes
  their owners, the controller writes new ids to the ledger and the pool
  fills again.
- A checkout with restrictive modes: the edge's image built from a copy of
  `demo/edge` whose files only their owner may read (0600, the script 0700)
  holds them at 0644 and 0755, and the edge made anew from it gets healthy
  and answers through its port.

A failure of a refused route, of a connection that must fail or of the
cleanup is a reason to stop and find out, never to weaken the test.

## Run it

On a host with Docker, from a checkout:

```sh
docker compose -f compose.demo.yaml up -d --build
```

The demo then answers on `http://127.0.0.1:8770`. Every setting has a
default. A `.env` beside the compose file or the environment changes it:

| Setting                                                                  | Default                           | What                                                                               |
| ------------------------------------------------------------------------ | --------------------------------- | ---------------------------------------------------------------------------------- |
| `BWTIDY_IMAGE`                                                           | the newest release, by digest     | the normal image the demo image is built on                                        |
| `DEMO_IMAGE`                                                             | `bwtidy-demo:local`               | the name the built demo image gets                                                 |
| `DEMO_EDGE_IMAGE`                                                        | `bwtidy-demo-edge:local`          | the name the built edge image gets                                                 |
| `DEMO_BUILD_CONTEXT`                                                     | `.`                               | the build context: the checkout, or a git URL                                      |
| `DEMO_BIND`, `DEMO_PORT`                                                 | `127.0.0.1`, `8770`               | where the edge is published                                                        |
| `DEMO_EDGE_PORT`                                                         | `80`                              | the port nginx listens on inside the edge, the published port maps to it           |
| `DEMO_TRUSTED_PROXIES`                                                   | empty                             | reverse proxies whose `X-Forwarded-For` is believed (Behind a reverse proxy)       |
| `DEMO_PUBLIC_BRIDGE`                                                     | `br-bwtidy-demo`                  | the bridge name of the network `public`, at most 15 characters (Limit the way out) |
| `DEMO_HOST`                                                              | empty                             | the public host name, for MCP's host check (`BWTIDY_MCP_HOSTS`)                    |
| `DEMO_SECURE_COOKIES`                                                    | empty                             | `1` behind HTTPS (`BWTIDY_SECURE_COOKIES`)                                         |
| `DEMO_COOKIE_NOTICE`                                                     | `1`                               | `0` skips the demo's cookie notice (`BWTIDY_COOKIE_NOTICE`)                        |
| `DEMO_POOL_READY`, `DEMO_MAX`                                            | 4, 6                              | the pool and the visitors at once                                                  |
| `DEMO_MAX_PENDING`                                                       | 2                                 | starts in flight (`BWTIDY_MAX_PENDING`)                                            |
| `DEMO_SESSION_IDLE`, `DEMO_SESSION_MAX`                                  | 900, 2700                         | seconds, the idle end and the hard maximum                                         |
| `DEMO_STATS_DEMOS`                                                       | 30                                | the ended demos the Usage section's active time covers (the wrapper)               |
| `DEMO_START_RATE`, `DEMO_START_BURST`, `DEMO_MCP_RATE`, `DEMO_MCP_BURST` | `6r/m`, 5, `10r/s`, 40            | the edge's limits per address                                                      |
| `DEMO_VAULTWARDEN_DATA_SIZE`, `DEMO_ACCOUNTS_SIZE`                       | `256m`, `512m`                    | the two tmpfs the visitors fill                                                    |

The server (`https://vaultwarden`) is no setting: the compose file names it,
and the wrapper refuses to start with any other.

The image: `demo/Dockerfile` starts `FROM` the image `BWTIDY_IMAGE` names and
installs `bwtidy_demo` into bwtidy's own venv with uv (the gateway starts
each worker with the `bwtidy` script beside its own Python, so a second venv
would not do): first the packages of `demo/uv.lock` at their locked
versions and hashes, then the project alone, both without resolving anything.
`demo/uv.lock` locks every package at the version of `backend/uv.lock`
(`scripts/demo-lock`), so a base built from the same commit already holds
them all. The bwtidy in the demo image is the base's, never the checkout's
sources.

Without `BWTIDY_IMAGE` the default of the Dockerfile applies, the image
`docker.io/tnek213/bwtidy:latest` pinned by its digest (`@sha256:`), so the
tag still means the newest release as of the last `scripts/update-deps` run,
which refreshes the digest (it reads an `ARG` default that is an image with a
tag, as it reads a `FROM` line). The compose file passes the build argument
only when `BWTIDY_IMAGE` is set, so the default has one home.

Both images set the mode of every file they copy from the build context
(`COPY --chmod`), 0644 or 0755 for what runs, owned by root, and never take it
from the checkout: a checkout made with umask 077 leaves its files 0600. The
controller imports `dev/fixture-personal.json` and attaches the files of
`dev/attachments/` as its own user, and a worker
reads `docs/restore.md` and `docs/restore.py` for every backup's `RESTORE.md`
and `restore.py` as its account's uid, so neither could read a file of mode
0600 owned by root.

The demo runs only a release. The default base is `latest`, the newest
release. A deployment builds the demo layer from a release's git tag on the
image of that same version, never from main or another commit, so the demo's
code always matches the bwtidy it wraps:

```sh
git checkout v1.0.0-beta.3
BWTIDY_IMAGE=docker.io/tnek213/bwtidy:1.0.0-beta.3 docker compose -f compose.demo.yaml up -d --build
```

Without a checkout, the host needs only `compose.demo.yaml`, and
`DEMO_BUILD_CONTEXT` names the repo for the builds, the release's tag after
`#`:

```sh
DEMO_BUILD_CONTEXT=https://github.com/tnek213/bwtidy.git#v1.0.0-beta.3 BWTIDY_IMAGE=docker.io/tnek213/bwtidy:1.0.0-beta.3 docker compose -f compose.demo.yaml up -d --build
```

`docker compose build` needs buildx 0.17 or later. With an older one, build
with plain docker and start without a build, as `scripts/demo-stack` does:

```sh
docker build -f demo/Dockerfile --build-arg BWTIDY_IMAGE=docker.io/tnek213/bwtidy:1.0.0-beta.3 -t bwtidy-demo:local .
docker build -f demo/edge/Dockerfile -t bwtidy-demo-edge:local .
docker compose -f compose.demo.yaml up -d --no-build
```

For local work the demo builds on the checkout's own bwtidy instead of a
published image, as `scripts/demo-stack` does (The stack test). Build the
normal image first (`docker build --target app -t bwtidy:demo-base .`) and
set `BWTIDY_IMAGE=bwtidy:demo-base`.

After a changed setting, `up -d` again makes the containers it concerns
anew. `docker compose -f compose.demo.yaml down` stops the stack and keeps
the ledger and the secrets. `down --volumes` removes them and the usage stats,
and with the ledger the promise that an id is never used twice, so use it for a
test stack only.

The controller's counts, from the host:

```sh
docker compose -f compose.demo.yaml exec controller python3 -c "
import urllib.request
token = open('/secrets/controller-token').read().strip()
request = urllib.request.Request('http://127.0.0.1:8100/status', headers={'Authorization': 'Bearer ' + token})
print(urllib.request.urlopen(request).read().decode())"
```

## Usage stats

The demo runs with bwtidy's opt-in usage stats on
(docs/reference/configuration.md, Usage stats): `compose.demo.yaml` sets
`BWTIDY_STATS=1` and keeps the file in a volume of its own,
`BWTIDY_STATS_DB=/stats/stats.db` on the `stats` volume, since the root file
system is read-only and the accounts are a tmpfs. The
stats are public by design: anyone can see whether the demo is used, which
operations work and when it was full.

What the demo adds to bwtidy's stats (`bwtidy_demo/stats.py`):

- Each render of the start page adds one to the UTC day's count in
  `demo_views`. This includes refreshes and bots. The recorder writes only the
  day and count. It keeps nothing about the viewer.

- The account of an event is the vault's four-word id
  (`create_gateway_app(stats_account=...)`), not bwtidy's opaque id. The id
  names a vault that is gone once its demo ended.
- Each capacity sample's `extra` (`stats_extra`) holds the number of demo
  vaults started since the last sample in `sessions`. Of these,
  `got_in_after_waiting` counts the ones that started on a retry and
  `warm_starts` the ones that got a warm session (see Warm sessions). Posts
  that join a start count nothing (see Start flow).
- `turned_away_no_vault` and `turned_away_full` count only a visitor's first
  refusal. The wrapper gives the "free" note when no vault is ready and the
  "full" note when the demo is full. A start the edge limits never reaches
  the wrapper.
- `wait_ms_total` and `wait_ms_max` measure how long a start takes, from the
  click until the wrapper hands out the logged in vault.
- `warm` counts sessions ready or being warmed at the sample (see Warm
  sessions). The wrapper asks the controller's `GET /status` every 20 seconds
  for `ready`, `building` and `max` (`DEMO_MAX`). It leaves the three out
  while the controller does not answer.
- The same `extra` holds `ended_active` and `ended_unloaded`. The list
  `ended_active` has the active seconds of every demo that loaded and ended
  since the last sample. The count `ended_unloaded` is of those that ended
  and never loaded. A demo hands them over once when it ends (End demo, the
  end of its session or the hard maximum). A demo ended by a restart of the
  wrapper is lost.
- The app's page loads `bwtidy_demo/static/activity.js`. The wrapper adds it
  to the head the way it adds the banner. The script sends one `POST
  /demo/activity?kind=load` when it runs. Then every 30 seconds it sends
  `kind=active` if the tab is visible and the visitor pressed a pointer or a
  key, turned the wheel or scrolled since the last tick. Each request has no
  body and the query holds only the kind, so nothing typed or pointed at
  leaves the browser.
- The route counts a report only for the routing cookie of a demo that was
  handed out. Any other report answers 204 and counts nothing. So a tab left
  open after its demo ended stays quiet. A cross-site one gets the start's 403.
  `kind=active` adds 30 seconds at most once per 25 seconds of the wall clock
  per demo. So a client cannot add more than real time. The wrapper keeps the
  numbers in RAM until the demo ends, and never a visitor's own timeline.

The public panel is the Usage section under the start button, made in the
HTML itself, so it works without JavaScript:

- The plain numbers of the last 200 days and of today (from midnight UTC):
  the demo vaults used, the UI operations and the MCP calls.
- The unexpected errors (the ones under Errors) beside them, with the time of
  the last one today or "none today". They cover the last 7 days or the time
  since the running version first showed up, whichever is longer. So a fix
  clears them 7 days after its release at the latest. The Errors table covers
  the same window. The stats keep one row per error with its count across all
  time. An error last seen in the window counts with its whole count.
- Under the tiles a line says what the totals cover. A short list follows
  with one row. **Time in use** is the median time the last
  `DEMO_STATS_DEMOS` (30) demos that loaded and ended were actively used in
  the browser. It shows as M:SS or H:MM:SS with the count of demos found
  (fewer early on). They are the newest entries of `ended_active` across the
  samples of the 200 days. Before the first of them ends the row says "no demo
  has ended yet".
- The closed section **How this demo server is doing** holds the numbers
  about the machine and setup that run the demo rather than about bwtidy. Its
  list has these rows:
    - **Had to wait** sums `turned_away_no_vault` and `turned_away_full`. In
      parentheses follow how many visitors got in on a retry
      (`got_in_after_waiting`) and how many found the demo full. The start
      page retries by itself, so neither reason turns a visitor away for good.
    - **Left during start** counts the demos that never loaded (the sum of
      `ended_unloaded`).
    - **Start time** is the average and longest wait from the click until the
      hand out. It depends on the hardware and shows from the first start on.
    - **Instant starts** counts the starts a warm session served (`warm_starts`)
      out of all starts. It shows whether keeping a session ready works and
      shows from the first start on.
- The list is a grid of two columns, the terms as wide as the longest. On a
  narrow screen a value wraps under itself and never under its term.
- A bar per UTC day of the last 14 days with today included. Each bar is the
  most demo sessions active at once that day. A sample's warm sessions are
  workers but no visitors, so they are left out (never below 0). The capacity
  (`DEMO_MAX`) runs across the bars as a dashed line with a marker on each
  day a visitor was turned away. The legend shows that day's total as "Had to
  wait". The table splits it into a column for no vault ready and one for
  full. A day without a sample has no bar. uPlot draws it from
  `/demo/stats.json`, and a table of the same days follows it for screen
  readers, collapsed by default.
- A table of the operations by channel (Web UI, MCP) with their succeeded,
  refused and failed counts, and the errors: per operation the exception's
  type and how often, never its frames. Both tables show plain Web UI
  operation names with the route in the tooltip. MCP rows use tool or method
  names. An operation the gateway could not match to a route, tool or method
  counts as `other`. This includes requests it had to count
  [before it learned the names](../docs/architecture/gateway.md#usage-stats).
  The table shows "Unrecognized API request" or "Unrecognized MCP call".
- Failed counts the operation's events with a status of 500 or above, the
  unexpected errors that also show under Errors. Refused counts every other
  answer that was not OK (summary's failed count minus Failed, never below
  0). So a tool call refused because MCP is off counts there. A paragraph
  under the table always says what the two columns mean.
- Notes under the table explain a row in words, so they work on a phone and
  with a keyboard. A note's row has a footnote mark (a link to the note in a
  `sup` element) with the note as its tooltip. The marks count from 1 in table
  order. `REASONS` in `bwtidy_demo/stats.py` holds the reasons bwtidy refuses
  an operation, keyed by channel, operation and status. A Refused count whose
  statuses include one gets its note. Today it names only the 409 of `POST
  /api/mcp`, which turning MCP on before making a token gets. Each
  unrecognized row gets a note too. The Web UI's adds its counts of 404, 405
  and answered (200 to 399) events.
- The closed **Extra** section shows today's counts and totals for start
  page views and demos started. The chart and its table group those counts
  by UTC week from Monday to Sunday. Weeks without traffic show zero. Views
  count from when tracking begins. Starts count as far back as the stored
  capacity samples.
- Both charts reach into the card's side padding. Their legends show the
  selected day or week in UTC. Each legend value keeps the width of the
  longest text it can show (at least four digits for a count). So hovering
  never changes a legend's lines. A legend stays on one line when that fits
  the chart's width, and otherwise wraps at a point set by the width alone.

`GET /demo/stats.json` answers what the panel shows. It adds a `demo` key to
`summary(conn, 200)` with the demo totals, `today` and `active_time` (`demos`,
`min`, `median`, `average` and `max` in whole seconds, all `null` before a
demo that loaded has ended) alongside the `days` and `traffic` for the charts.
`active_time` adds `never_loaded`, the count of the demos that never loaded.
`not_ok` counts the events of the 200 days that were not OK by `channel`,
`operation` and `status`, which the Refused and Failed columns and the notes
read from the events table. Its
`errors` cover the errors' window instead of the 200 days. The `demo` key names
that window in `errors_window` (`since` and `version`, which is `null` when the
7 days win). `today` adds `errors_last_seen`, the newest error of the day or
`null`. The HTML
and JSON use the same summary cached for 60 seconds. Neither holds a vault id,
a visitor's own timeline, a frame or a fingerprint. A read that fails shows
"The usage numbers cannot be shown right now." on the start page and answers
503, a start still works. With `BWTIDY_STATS` off the page has no Usage
section and the route answers 404.

uPlot (MIT) is vendored in `bwtidy_demo/static/uplot/`, the two files of its
npm package as they are, with `VENDORED.md` naming the version, the source and
the sums. Under `/demo/static/` the wrapper serves only `uplot/uPlot.min.css`,
`uplot/uPlot.iife.min.js`, `usage.js`, `activity.js` and `start.js`. The start
page loads `start.js` even with stats off (see Start flow). It loads nothing
from another host. The page keeps the start page's colors and font.

The full stats, with the top errors and their frames, are for the operator
where the demo runs:

```sh
docker compose -f compose.demo.yaml exec demo bwtidy stats --days 30
docker compose -f compose.demo.yaml exec demo bwtidy stats --json
```

### Leaving the operator out

The operator's own checks of the demo would count like any visitor's.
`DEMO_UNCOUNTED_KEY` holds a secret key that leaves a browser out. Opening
`/demo?uncounted=KEY` in that browser sets the cookie `bwtidy_demo_uncounted`
with the key as its value. The cookie is HttpOnly and SameSite=Strict with
`Path=/demo`. It is Secure per `BWTIDY_SECURE_COOKIES` and lasts one year.

The answer is a 303 to `/demo` that takes the key out of the address bar. It
renders no page and counts no view. A wrong key gets the same 303 without the
cookie, so the answer tells no guess apart. The gateway's access log shows
`uncounted=REDACTED` for every occurrence of the parameter, even for a wrong
or empty key.

Nothing that browser does on the demo is recorded:

- its start page views
- its starts and the starts turned away
- the activity reports and the end of its demo
- the requests of its demo as events or errors

The stats drop these rather than flag them. An empty or unset key turns the
feature off and the parameter is ignored. The wrapper refuses a key shorter
than 16 characters or with a character outside `A-Za-z0-9_-`. Its message
names the setting and never the key. `openssl rand -hex 24` makes a good one.

Anyone who has the key can leave themselves out. That only lowers the numbers.

## Memory

Measured on 2026-11-26 with `scripts/demo-stack up` (bwtidy 0.1.0a1 at
v0.1.0-alpha.1-30-gd3c16ef, bw 2026.10.0, Vaultwarden 1.37.4), a visitor
being `POST /demo/start` through the edge followed by `GET /api/session`.
`docker stats --no-stream`, in MiB, with the pool full (2 vaults ready):

| Visitors | edge | demo | controller | vaultwarden | total |
| -------- | ---- | ---- | ---------- | ----------- | ----- |
| 0        | 10   | 42   | 44         | 15          | 111   |
| 1        | 10   | 261  | 44         | 18          | 333   |
| 2        | 11   | 486  | 44         | 19          | 560   |
| 3        | 11   | 704  | 44         | 20          | 779   |

Processes, `pids.current` in each container's cgroup, the peak of samples
taken while 6 visitors started (2026-11-26, the same versions, a heartbeat
sent for each so none ended): edge 14, demo 101 (about 15 per visitor), controller
16, vaultwarden 42. The demo's peak memory was 1,311 MiB with the 6 visitors
and the controller's 226 MiB.

Each visitor costs about 220 MiB in the demo container and 2 to 3 MiB in
Vaultwarden. The split of one visitor in the demo container (RSS, from
`/proc`, since the image has no `ps`):

| Process                            | RSS        |
| ---------------------------------- | ---------- |
| `bw serve` (node), per visitor     | 205-215 MB |
| the worker (`bwtidy`), per visitor | 91 MB      |
| the gateway, once                  | 62-65 MB   |

The two RSS figures add up to more than the 220 MiB the container's cgroup
counts, because the processes share the pages of the Python and node
binaries. The controller is at 44 MiB when it idles and peaks at about 210
MiB while it builds a vault (it runs bw for the login and the import), so
allow for one such peak. A start takes about 13 s and a vault build about 12
s on the machine of the measurement.

The two tmpfs that visitors can fill count as memory once full: up to 512
MiB for the accounts (`DEMO_ACCOUNTS_SIZE`) and 256 MiB for Vaultwarden
(`DEMO_VAULTWARDEN_DATA_SIZE`). A fixture vault is far below that.

The budget for a 4 GB x86 VPS, with about 1 GB kept for the OS and peaks:

| Part                                                                       | MiB         |
| -------------------------------------------------------------------------- | ----------- |
| the four containers with no visitor                                        | 111         |
| 6 visitors at 220 MiB plus 3 in Vaultwarden                                | 1,340       |
| the controller's peak while it builds                                      | 170 more    |
| two starts in flight (`BWTIDY_MAX_PENDING`), about 100 each for bw's login | 200         |
| tmpfs full (both)                                                          | 768         |
| total in the worst case                                                    | about 2,600 |

That is under the 3 GB that remain after the 1 GB, so the default stays at
`DEMO_MAX=6` and `BWTIDY_MAX_WORKERS=6`, and `DEMO_POOL_READY=4` (a ready
vault is only a user in Vaultwarden, no process, so the pool costs almost
nothing). A build takes about 12 s, so a pool of 4 serves a burst of starts
while new vaults build. A warm session (`DEMO_WARM`, see Warm sessions) is a
logged in worker and costs a visitor's memory of about 220 MiB. It takes one
of the 6 slots, so it stays inside the same budget and adds nothing to the
total. 8 visitors would add 440 MiB and reach the limit with full tmpfs, so a
bigger machine is what raises `DEMO_MAX`, by about 220 MiB each.

## Private, through an SSH tunnel

For a host where only the maintainer may reach the demo (the demo is not
public there). Keep the default `DEMO_BIND=127.0.0.1`, so the edge listens
on loopback of the host and nothing else can connect:

```sh
git clone --branch v1.0.0-beta.3 https://github.com/tnek213/bwtidy.git
cd bwtidy
BWTIDY_IMAGE=docker.io/tnek213/bwtidy:1.0.0-beta.3 docker compose -f compose.demo.yaml up -d --build
```

From a laptop, an SSH tunnel brings the port over, and the demo is at
`http://localhost:8770`:

```sh
ssh -L 8770:127.0.0.1:8770 HOST
```

The cookies then travel over http on loopback, so leave
`DEMO_SECURE_COOKIES` empty.

Why a tunnel and not a name that only the Tailnet resolves behind a reverse
proxy: a name is only hidden, not closed. The proxy listens on its address
and answers whatever name a request carries, so anyone who finds the address
(or guesses the name, which certificate transparency logs and DNS scans
often reveal) gets the demo. A port on loopback has no address anyone else
can reach, and the tunnel is authenticated by SSH.

## On a VPS

For a public demo. What it needs: a 4 GB x86 (amd64) machine (the budget in
Memory), Docker with Compose, a name in DNS that points at it and ports 80
and 443 open. The demo stack stays bound to loopback and a reverse proxy in
front of it holds the certificate for the public name.

1. Put these in a `.env` beside `compose.demo.yaml`, with the public name:

   ```sh
   BWTIDY_IMAGE=docker.io/tnek213/bwtidy:1.0.0-beta.3
   DEMO_HOST=demo.example.org
   DEMO_SECURE_COOKIES=1
   ```

   `DEMO_SECURE_COOKIES=1` sets the Secure flag on the cookies, which only
   works behind HTTPS. `DEMO_HOST` lets MCP's host check accept the name.
   `BWTIDY_IMAGE` pins the normal image to a release, so the demo
   runs a bwtidy somebody chose.

2. Build from the tag of that release with a remote git context, so the VPS
   needs no checkout of the sources (only `compose.demo.yaml`, taken from
   the same tag):

   ```sh
   DEMO_BUILD_CONTEXT=https://github.com/tnek213/bwtidy.git#v1.0.0-beta.3 docker compose -f compose.demo.yaml up -d --build
   ```

   With a buildx older than 0.17, build with plain docker as in Run it.

3. A reverse proxy for the public name, which sets no limits of its own
   (the edge has them). Caddy gets the certificate by itself:

   ```text
   demo.example.org {
       reverse_proxy 127.0.0.1:8770
   }
   ```

   The same with nginx and a certificate from certbot:

   ```nginx
   server {
       listen 443 ssl;
       server_name demo.example.org;
       ssl_certificate     /etc/letsencrypt/live/demo.example.org/fullchain.pem;
       ssl_certificate_key /etc/letsencrypt/live/demo.example.org/privkey.pem;
       location / {
           proxy_pass http://127.0.0.1:8770;
           proxy_set_header Host $host;
           proxy_buffering off;
           proxy_read_timeout 300s;
       }
   }
   ```

   The edge limits go by the address of the peer. Behind the proxy that is
   the proxy for every visitor, unless the edge trusts the proxy's
   `X-Forwarded-For` (Behind a reverse proxy).

Updating: check out the new release's tag or set it in `DEMO_BUILD_CONTEXT`,
set its version in `BWTIDY_IMAGE` and run the `up -d --build` again. Every
container that changed is made anew, and every demo running ends with it
(Vaultwarden starts empty). The ledger volume stays, so no id is used twice.

Logs: `docker compose -f compose.demo.yaml logs -f demo controller edge`
(each log is capped at 3 files of 10 MB). The controller's counts are in the
last command of Run it: ready, taken, building and failed. Failed above 0 for
long is a vault that cannot be built, and the controller log says why.

What to watch:

- Memory: `docker stats --no-stream`, about 110 MiB with no visitor and 220
  MiB for each. Taken at the limit of 6 with the machine near its memory is a
  reason to lower `DEMO_MAX`.
- The ledger volume: it grows by one line (an id) for every vault ever made,
  so `docker system df -v` and the size of `ledger` show it. It stays small
  (tens of bytes a vault) for years, and it is never cleared.
- The tmpfs: a demo container whose `/data/accounts` is full fails starts.
  `docker compose -f compose.demo.yaml exec demo df -h /data/accounts`.

## What a visitor can and cannot do

For a review of the demo's safety. The tests of the stack
(`scripts/demo-stack test`) check every line of it.

A visitor can:

- Start one demo at a time, which logs bw in server side to a fresh vault of
  its own on the demo's Vaultwarden, seeded like the dev vault's personal
  part (made-up data). No field of the demo asks for a credential.
- Use everything bwtidy does on that vault: sort, edit, delete, restore,
  commit and undo, with the backups of the account.
- Create an MCP token (valid at most 1 day) and use `/mcp` for that vault
  only. The token opens nothing else.
- End the demo (End demo, Lock, MCP's `end_session`). Idle for 15 minutes,
  a closed tab for 2 minutes and a total of 45 minutes end it too. Its
  account directory, backups and Vaultwarden user are then deleted.

A visitor cannot:

- Log in to any other server or account: `BWTIDY_ALLOWED_SERVERS` holds only
  the demo's Vaultwarden, the routes that create or change a login or an
  account are refused (Refused routes), and no container but the edge has a
  route out of the host (which `scripts/demo-egress` limits, Limit the way
  out).
- See or reach another visitor's vault: each has its own account directory,
  its own uid and cookies, and its own Vaultwarden user.
- Reach Vaultwarden's admin page, the controller or the demo gateway
  directly: only the edge is published, and it forwards to the gateway alone.
- Get a vault the same id twice: the ledger keeps every id ever used.
- Fill the machine: the tmpfs have sizes, request bodies are 1 MB, the
  edge rate limits starts and MCP, and `DEMO_MAX` caps the visitors.
- Keep a demo beyond its maximum, or a token beyond 1 day.
