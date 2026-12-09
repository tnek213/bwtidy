# The container

bwtidy ships as one image and runs as one container. The picture shows what
listens where and what each process keeps on which mount. The sockets lie in
the account's socket directory under `/data/accounts/.run/`
([How accounts are kept apart](../explanation/isolation.md#what-each-uid-owns)).

```graphviz alt="The host's 127.0.0.1:8765 (the default of BWTIDY_HOST_PORT) leads to the gateway, which runs as root and listens on port 8000 in the container. The gateway reaches each account's worker on its app.sock and the worker its own bw serve on bw.sock. Only bw serve and the bw commands of the worker talk to your server outside the container. The gateway writes the usage stats on /stats and makes the account directories on /data/accounts and /backups. A worker keeps its account's files on /data/accounts and its backups on /backups."
digraph {
  nodesep=0.3
  ranksep=0.45
  fontname="sans-serif"
  node [fontname="sans-serif" fontsize=13 shape=box style="rounded,filled" fillcolor="#ffffff" color="#5c6bc0" margin="0.12,0.06"]
  edge [fontname="sans-serif" fontsize=12 color="#455a64"]
  host [label="127.0.0.1:8765 on the host\n(BWTIDY_HOST_PORT)" fillcolor="#e8eaf6"]
  subgraph cluster_container {
    label="The container bwtidy" labeljust=l style="rounded" color="#5c6bc0" fontcolor="#283593"
    gateway [label="Gateway as root\non port 8000"]
    worker [label="Worker as the\naccount's uid\non app.sock"]
    serve [label="bw serve on bw.sock\nand bw commands,\nas the account's uid"]
    node [shape=cylinder fillcolor="#f1f8e9" color="#558b2f"]
    stats [label="/stats\nbwtidy-stats"]
    accounts [label="/data/accounts\nbwtidy-accounts"]
    backups [label="/backups\nbwtidy-backups or\nBWTIDY_BACKUPS"]
  }
  server [label="Your server" fillcolor="#e8eaf6"]
  host -> gateway [label=" HTTP"]
  gateway -> worker [label=" HTTP"]
  worker -> serve [label=" HTTP"]
  serve -> server [label=" HTTPS"]
  edge [style=dashed color="#558b2f"]
  gateway -> stats
  gateway -> accounts
  gateway -> backups
  worker -> accounts
  worker -> backups
}
```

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
health check on `/api/health`. Port 8000 is the only port published. `bw serve`
has no authentication of its own, so it only ever listens on its socket.
`compose.yaml` sets `BWTIDY_BACKUPS_ROOT=/backups` and
`BWTIDY_STATS_DB=/stats/stats.db` for the mounts.

A stop gets 150 seconds. `STOP_TIMEOUT` in `gateway/workers.py` plus the
gateway's request drain must stay below that.

Without the worker settings `main.py` runs as a single-user backend on a TCP
port. The integration tests use this mode.

## The stages of the image

The `app` stage adds to its base image only what runs. The picture shows what
it takes from each build stage. npm, uv and the sources stay in the build
stages, as every package in the image is code that a scanner reports on and an
attacker could use.

```graphviz alt="The stages of the Dockerfile. frontend, bitwarden-cli-source and bitwarden-cli start from the node image, docs, backend and app from the python image. bitwarden-cli takes the open source build of the Bitwarden CLI from bitwarden-cli-source. app takes node and bw from bitwarden-cli, the built frontend from frontend, the venv from backend and the site from docs. docs and backend use uv while they build. dev starts from app and adds uv."
digraph {
  nodesep=0.25
  ranksep=0.4
  fontname="sans-serif"
  node [fontname="sans-serif" fontsize=13 shape=box style="rounded,filled" fillcolor="#ffffff" color="#5c6bc0" margin="0.12,0.06"]
  edge [fontname="sans-serif" fontsize=12 color="#455a64"]
  uv [fillcolor="#e8eaf6"]
  subgraph cluster_node {
    label="FROM node" labeljust=l style="rounded" color="#90a4ae" fontcolor="#455a64"
    source [label="bitwarden-cli-source"]
    cli [label="bitwarden-cli"]
    frontend
  }
  subgraph cluster_python {
    label="FROM python" labelloc=b labeljust=r margin=16 style="rounded" color="#90a4ae" fontcolor="#455a64"
    docs
    backend
    app [fillcolor="#f1f8e9" color="#558b2f"]
  }
  dev [fillcolor="#e8eaf6"]
  source -> cli [label=" open source\n build"]
  cli -> app [label=" node\n and bw"]
  frontend -> app [label=" the built\n frontend"]
  backend -> app [label=" the venv"]
  docs -> app [label=" the site"]
  app -> dev [label=" FROM"]
  edge [style=dashed]
  uv -> docs
  uv -> backend
  uv -> dev
}
```

The venv holds the backend with its dependencies but no tests. bw runs with
`docker/unref-share-timers.js`, which makes a bw command exit as soon as it has
answered. `docs/restore.md` and `docs/restore.py` sit in `/app/docs` because
every backup holds them as its RESTORE.md and its `restore.py`. The venv's
`bwtidy` command is linked into `/usr/local/bin` for `bwtidy stats`, so the
image's own python3 stays first on PATH.

That bw is the open source build of the Bitwarden CLI from the commit of
Bitwarden's source that `docker/bitwarden-cli/source.json` pins. It replaces
the npm package's own build, which `docker/bitwarden-cli/package-lock.json`
installs with the packages it brings along. The npm package is Bitwarden's
commercial build, so a build that bundles a module under `bitwarden_license/`
fails.

The `docs` stage builds the docs site at `/app/site` with
`scripts/docs-site build` from `zensical.toml`, `docs/` and
`overrides/main.html`. It uses the Zensical of the backend's dependency group
`docs`, which stays out of the app's venv. The workflow
`.github/workflows/docs.yml` builds the same site and publishes it on GitHub
Pages. The gateway serves the site to anyone without a login, and no request
under `/docs` reaches a worker. The site loads nothing from another host and
sends the referrer only to its own, so the address of a self-hosted bwtidy
stays private. Its header's version and star count are written at build
time.

The `dev` stage is the app container of the dev stack (`compose.dev.yaml`). It
runs the tests from a mount of `backend/` and mounts the worktree's `docs/` at
`/app/docs` read-only. Its docs site is the one its image was built with, so
`scripts/docs-site serve` previews a change of the docs.
