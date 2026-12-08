# The container

bwtidy ships as one image and runs as one container. The gateway listens on
port 8000 in the container. A worker answers on `app.sock` in its account's
socket directory under `/data/accounts/.run/` and its `bw serve` on `bw.sock`
beside it ([spec.md, Socket directories](../spec.md#socket-directories)).

## How it runs

`compose.yaml` runs the image of the `Dockerfile` target `app` as the
container `bwtidy`. `BWTIDY_IMAGE` and `BWTIDY_VERSION` name the image in the
`.env` made from `example.env`. The published image is
`docker.io/tnek213/bwtidy`, which the GitHub Actions workflow "Image" builds
and pushes for every release. `compose.build.yaml` builds it from the checkout
as `bwtidy:local` instead, and [Run bwtidy](../how-to/run.md) says how to run
it.

The container has a read-only root file system with a tmpfs `/tmp`. It has
only the capabilities the gateway needs to start workers as other uids, and a
health check on `/api/health`. Its port 8000 is published on the host's
`127.0.0.1` (8765 by default).

It mounts three places:

- the volume `bwtidy-accounts` at `/data/accounts`
- the backups at `/backups`, the volume `bwtidy-backups` or the host
  directory that `BWTIDY_BACKUPS` names (with `BWTIDY_BACKUPS_ROOT=/backups`)
- the volume `bwtidy-stats` at `/stats` (with
  `BWTIDY_STATS_DB=/stats/stats.db`)

A stop gets 150 seconds. `STOP_TIMEOUT` in `gateway/workers.py` plus the
gateway's request drain must stay below that.

Without the worker settings `main.py` runs as a single-user backend on a TCP
port. The integration tests use this mode.

## The stages of the image

The `app` stage holds the backend's source with its installed dependencies but
no tests. It also holds the built frontend and bw with
`docker/unref-share-timers.js`, which makes a bw command exit as soon as it
has answered. `docs/restore.md` sits at `/app/docs/restore.md` because every
backup holds it as its RESTORE.md. The venv's `bwtidy` command is linked into
`/usr/local/bin` for `bwtidy stats`, so the image's own python3 stays first on
PATH.

That bw is the open source build of the Bitwarden CLI. The
`bitwarden-cli-source` stage builds it from the commit of Bitwarden's source
that `docker/bitwarden-cli/source.json` pins. The `bitwarden-cli` stage puts
that build in place of the npm package's own and installs the packages it
brings along from `docker/bitwarden-cli/package-lock.json`.

The `docs` stage builds the docs site at `/app/site` with
`scripts/docs-site build` from `zensical.toml`, `docs/` and
`overrides/main.html`. It uses the Zensical of the backend's dependency group
`docs`, which stays out of the app's venv. The workflow
`.github/workflows/docs.yml` builds the same site and publishes it on GitHub
Pages.

The `dev` stage is the app container of the dev stack (`compose.dev.yaml`). It
runs the tests from a mount of `backend/` and mounts the worktree's `docs/` at
`/app/docs` read-only. Its docs site is the one its image was built with, so
`scripts/docs-site serve` previews a change of the docs.
