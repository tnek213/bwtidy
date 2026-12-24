# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

## every image by tag and digest, so a rebuild starts from the same base (scripts/update-deps
## refreshes the digests, Dependabot proposes new ones)
FROM ghcr.io/astral-sh/uv:0.14@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM node:26-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS node

FROM node AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
RUN npm run build

## the open source build of the Bitwarden CLI, built from Bitwarden's source at the commit
## docker/bitwarden-cli/source.json pins. Bitwarden's npm package is their commercial build, which
## bundles code under the Bitwarden License. git and the monorepo's tree stay in this stage.
FROM node AS bitwarden-cli-source
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
COPY docker/bitwarden-cli/source.json /src/source.json
WORKDIR /src/clients
## a tag can move, so the build fetches the pinned commit and fails while the tag names another one
RUN repository="$(node -p 'require("/src/source.json").repository')" \
    && tag="$(node -p 'require("/src/source.json").tag')" \
    && commit="$(node -p 'require("/src/source.json").commit')" \
    && tagged="$(git ls-remote "$repository" "refs/tags/$tag" "refs/tags/$tag^{}" \
        | awk -v ref="refs/tags/$tag" '$2 == ref { plain = $1 } $2 == ref "^{}" { peeled = $1 } END { print peeled ? peeled : plain }')" \
    && if [ "$tagged" != "$commit" ]; then \
        echo "The tag $tag of $repository names the commit '$tagged', source.json pins $commit" >&2; \
        exit 1; \
    fi \
    && git init --quiet \
    && git fetch --quiet --depth 1 "$repository" "$commit" \
    && git checkout --quiet FETCH_HEAD \
    && rm -rf .git
## no install scripts: they build native modules of the desktop app and of tools such as nx and
## set up git hooks, the CLI's webpack build needs none of them
RUN npm ci --ignore-scripts --no-fund --no-audit
RUN cd apps/cli && npm run build:oss:prod
## a module under bitwarden_license in the bundle stops the build. The pattern names the source
## folders, as the bundled package.json names bitwarden_license/bit-cli/webpack.config.js in its
## build:bit scripts, a plain string and no code.
RUN if grep -o 'bitwarden_license/bit-c[a-z]*/src/[^"]*' apps/cli/build/*.js; then \
        echo "apps/cli/build includes code under the Bitwarden License (the modules above)" >&2; \
        exit 1; \
    fi
## where the CLI's corresponding source is, for the image to say so beside the build
RUN node -e 'const s = require("/src/source.json"); console.log(`The build of the Bitwarden CLI is its open source build (GPL-3.0, LICENSE_GPL.txt), built from ${s.repository} at the tag ${s.tag}, commit ${s.commit}.`)' > /src/SOURCE
## the build bundles @bitwarden/sdk-internal (GPL-3.0), whose npm package holds only its compiled
## WebAssembly and names the commit of its repository in VERSION. SOURCE names that source too, and
## a WebAssembly file in the build that is not the SDK's stops the build, as SOURCE would not name
## its source. The SDK's package.json, VERSION and LICENSE go beside SOURCE with the sha256 of its
## WebAssembly files.
RUN sdk=node_modules/@bitwarden/sdk-internal \
    && mkdir /src/sdk-internal \
    && (cd "$sdk" && sha256sum *.wasm node/*.wasm) > /src/sdk-internal/wasm.sha256 \
    && bundled=0 \
    && for wasm in apps/cli/build/*.wasm; do \
        [ -e "$wasm" ] || continue; \
        sum="$(sha256sum "$wasm" | cut -d ' ' -f 1)"; \
        if ! grep -q "^$sum " /src/sdk-internal/wasm.sha256; then \
            echo "$wasm is no WebAssembly of @bitwarden/sdk-internal, so SOURCE would not name its source" >&2; \
            exit 1; \
        fi; \
        bundled=$((bundled + 1)); \
    done \
    && if [ "$bundled" = 0 ]; then \
        echo "apps/cli/build holds no WebAssembly of @bitwarden/sdk-internal, check whether SOURCE should still name its source" >&2; \
        exit 1; \
    fi \
    && commit="$(cat "$sdk/VERSION" 2>/dev/null || true)" \
    && if ! printf '%s' "$commit" | grep -Eqx '[0-9a-f]{40}'; then \
        echo "$sdk/VERSION is missing or holds '$commit', not a commit of 40 hex characters, so SOURCE cannot name the SDK's source" >&2; \
        exit 1; \
    fi \
    && repository="$(node -p 'const r = require("./'"$sdk"'/package.json").repository; (typeof r === "string" ? r : r.url).replace(/^git\+/, "").replace(/\.git$/, "")')" \
    && if ! printf '%s' "$repository" | grep -Eqx 'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+'; then \
        echo "$sdk/package.json names the repository '$repository', not a GitHub repository" >&2; \
        exit 1; \
    fi \
    && version="$(node -p 'require("./'"$sdk"'/package.json").version')" \
    && echo "It bundles the compiled @bitwarden/sdk-internal $version (GPL-3.0, sdk-internal/LICENSE), built from $repository at the commit $commit." >> /src/SOURCE \
    && cp "$sdk/package.json" "$sdk/VERSION" "$sdk/LICENSE" /src/sdk-internal/

## the Bitwarden CLI and every package it brings along, as its own lock file pins them, its build
## replaced by the open source one. npm stays in this stage: the app stage takes node and the
## installed tree only.
FROM node AS bitwarden-cli
WORKDIR /usr/local/lib/bitwarden-cli
COPY docker/bitwarden-cli/package.json docker/bitwarden-cli/package-lock.json ./
RUN npm ci --no-fund --no-audit
## the npm package's build is the one with code under the Bitwarden License, and its package.json
## names a LICENSE.txt the package does not hold
RUN rm -rf node_modules/@bitwarden/cli/build
COPY --from=bitwarden-cli-source /src/clients/apps/cli/build node_modules/@bitwarden/cli/build
COPY --from=bitwarden-cli-source /src/SOURCE /src/clients/LICENSE_GPL.txt node_modules/@bitwarden/cli/
COPY --from=bitwarden-cli-source /src/sdk-internal node_modules/@bitwarden/cli/sdk-internal

FROM python:3.15-slim-trixie@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f AS python

## the documentation site the gateway serves at /docs/, built strictly with the Zensical that
## backend/uv.lock pins (the backend's group docs, without bwtidy and its dependencies)
FROM python AS docs
ENV UV_PYTHON=/usr/local/bin/python3 \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy
## resvg draws the text of a diagram with the system's fonts and the base image has none. This
## stage only, the app stage stays without them.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY backend/pyproject.toml backend/uv.lock backend/
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    uv sync --project backend --locked --only-group docs
COPY scripts/docs-site scripts/
## the version the restore page names, as in every backup's RESTORE.md
COPY backend/src/bwtidy/version.py backend/src/bwtidy/
COPY zensical.toml ./
COPY overrides/ overrides/
COPY docs/ docs/
## the Kroki server that renders the diagrams of the docs, https://kroki.io when empty
ARG BWTIDY_KROKI_URL=""
## the repo's star count for the header comes in as an arg too, as the docs ask GitHub for nothing
## (the image workflow looks it up, scripts/docs-site leaves it out when empty)
ARG BWTIDY_STARS=""
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/src/.cache,sharing=locked \
    scripts/docs-site build /site
## the build has no .git, so the commit comes in as an arg after the cached site build. The stamp
## puts it into the restore text and every improvement link without building the site again.
ARG BWTIDY_COMMIT=""
RUN scripts/docs-site stamp /site

## the backend's venv, built at the path the app stage runs it from (its scripts name that path),
## so uv's cache and the sources stay out of the image
FROM python AS backend
## Python writes source hashes into bytecode when it sees the commit time
ARG SOURCE_DATE_EPOCH
## use the image's Python, never a uv managed download
ENV UV_PYTHON=/usr/local/bin/python3 \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
## dependencies first, so a source change does not reinstall them
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    uv sync --locked --no-dev --no-install-project
COPY backend/src ./src
## uv records change times in uv_cache.json by default. Only in this fresh build stage,
## use the commit time as its cache key instead.
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    printf '\n[tool.uv]\ncache-keys = [{ env = "SOURCE_DATE_EPOCH" }]\n' >> pyproject.toml \
    && uv sync --locked --no-dev --no-editable

FROM python AS app

## pip comes with the base image and nothing here runs it (the venv is built by uv in the backend stage)
RUN rm -rf /usr/local/lib/python3.15/site-packages/pip /usr/local/lib/python3.15/site-packages/pip-*.dist-info \
    /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.15

## node links libatomic.so.1, which the node image has and the Python image lacks
## keep the install logs and ldconfig's inode cache out of this layer
RUN --mount=type=tmpfs,target=/var/log \
    --mount=type=tmpfs,target=/var/cache/ldconfig \
    apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=bitwarden-cli /usr/local/bin/node /usr/local/bin/node
COPY --from=bitwarden-cli /usr/local/lib/bitwarden-cli/node_modules /usr/local/lib/bitwarden-cli/node_modules

## a COPY --chmod into a directory it creates gives that directory the file's mode under a recent
## BuildKit (0644, which only root can enter), so every directory such a COPY writes into is made
## here with its own mode first
RUN mkdir -p -m 0755 /usr/local/lib/bwtidy /app/docs

## bw exits once it has answered instead of 2 s later (see the file). exec keeps the pid, so a
## SIGTERM to bw reaches node. The workers run bw as the account's uid, hence the file modes and
## the second bw --version as a user that is not root.
COPY --chmod=0644 docker/unref-share-timers.js /usr/local/lib/bwtidy/
RUN printf '#!/bin/sh\nexec /usr/local/bin/node --require %s %s "$@"\n' \
        /usr/local/lib/bwtidy/unref-share-timers.js \
        /usr/local/lib/bitwarden-cli/node_modules/@bitwarden/cli/build/bw.js > /usr/local/bin/bw \
    && chmod 755 /usr/local/bin/bw \
    && bw --version \
    && home="$(mktemp -d)" \
    && chown 65534:65534 "$home" \
    && setpriv --reuid=65534 --regid=65534 --clear-groups env HOME="$home" bw --version \
    && rm -rf /root/.config "$home"

## the gateway makes one directory per account in here, owned by the account's uid
RUN mkdir -p /data/accounts

COPY --from=backend /app/backend/.venv /app/backend/.venv
## for `docker compose exec bwtidy bwtidy stats` (docs/reference/configuration.md). A link of the
## one command, not the venv's bin on PATH, so python3 (the health check's) stays the image's own.
RUN ln -s /app/backend/.venv/bin/bwtidy /usr/local/bin/bwtidy
COPY --from=frontend /src/frontend/dist /app/static
## every backup holds them as RESTORE.md and restore.py (collect.RESTORE_DOC and RESTORE_SCRIPT).
## The worker that reads them runs as the account's uid. Every file the app stage copies from the
## build context gets its mode here, as a checkout made with umask 077 leaves them 0600. Their
## directory is made above.
COPY --chmod=0644 docs/restore.md /app/docs/restore.md
COPY --chmod=0644 docs/restore.py /app/docs/restore.py
COPY --from=docs /site /app/site

ENV BWTIDY_HOST=0.0.0.0 \
    BWTIDY_PORT=8000 \
    BWTIDY_ACCOUNTS_DIR=/data/accounts \
    BWTIDY_STATIC_DIR=/app/static \
    BWTIDY_DOCS_DIR=/app/site

## the build has no .git, so the hash comes in as an arg after the expensive layers.
## Without it /api/health answers the package version alone.
ARG BWTIDY_COMMIT=""
ENV BWTIDY_COMMIT="$BWTIDY_COMMIT"

## the gateway runs as root so it can start each account's worker as that account's uid
USER 0:0
WORKDIR /data/accounts
EXPOSE 8000
CMD ["/app/backend/.venv/bin/bwtidy-gateway"]

## integration tests start the app themselves, so this target must not start a second bw serve.
## They run the single-user backend as uid 1000, scripts/e2e and scripts/dev-app start the
## gateway as root (scripts/dev-vault exec --root).
FROM app AS dev
COPY --from=uv /uv /uvx /usr/local/bin/
## use the image's Python, never a uv managed download
ENV UV_PYTHON=/usr/local/bin/python3 \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
RUN groupadd --gid 1000 app \
    && useradd --uid 1000 --gid 1000 --home-dir /home/app --shell /bin/sh app \
    && mkdir -p /data/app /data/bw /home/app \
    && chown 1000:1000 /data/app /data/bw /home/app
## keeps uv in the container away from a backend/.venv mounted from the host
ENV UV_PROJECT_ENVIRONMENT=/home/app/venv \
    BWTIDY_DATA_DIR=/data/app \
    BITWARDENCLI_APPDATA_DIR=/data/bw \
    HOME=/home/app
USER 1000:1000
WORKDIR /home/app
CMD ["sleep", "infinity"]
