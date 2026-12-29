# Dependency patches

A patch here raises a dependency that something else holds back at a version
with a security flaw. Each one is temporary: once the parent or the base image
has the fix, the patch does nothing useful and an npm override can even hold
the package back. This page lists every patch, so that none is forgotten.

| Package | Where | Why | Added | Remove when |
| --- | --- | --- | --- | --- |
| `node-forge` 1.5.0 | `docker/bitwarden-cli/package.json` | A certificate can pass for the wrong host ([GHSA-9qhm-wq3j-j774](https://github.com/advisories/GHSA-9qhm-wq3j-j774)) or be issued for the wrong name ([GHSA-v27q-xm59-5w47](https://github.com/advisories/GHSA-v27q-xm59-5w47)). A changed certificate can still pass its signature check ([GHSA-q5xr-2c22-5qfr](https://github.com/advisories/GHSA-q5xr-2c22-5qfr), [GHSA-4f24-j528-49r3](https://github.com/advisories/GHSA-4f24-j528-49r3)). Restrictions on an issuer ([GHSA-j9p8-jr9h-jf4f](https://github.com/advisories/GHSA-j9p8-jr9h-jf4f), [GHSA-4f2g-8g52-xpr2](https://github.com/advisories/GHSA-4f2g-8g52-xpr2)) or on names ([GHSA-cr65-7wx4-q5vw](https://github.com/advisories/GHSA-cr65-7wx4-q5vw), [GHSA-8vcw-c7rf-mfwq](https://github.com/advisories/GHSA-8vcw-c7rf-mfwq), [GHSA-m29p-c7xq-xwj3](https://github.com/advisories/GHSA-m29p-c7xq-xwj3)) can be ignored. 1.5.0 is the first version without all nine. The Bitwarden CLI asks for 1.4.0, which has them. It does not affect bwtidy, as the CLI never checks or issues a certificate with node-forge. OpenSSF Scorecard counts it all the same. | 2026-12-29 | The CLI asks for `1.5.0` or later |
| `multer` 2.5.0 | `docker/bitwarden-cli/package.json` | A request can make a server stop responding ([GHSA-q7qp-rjg7-q26m](https://github.com/advisories/GHSA-q7qp-rjg7-q26m)). The Bitwarden CLI asks for 2.4.0, which has the flaw. It does not affect bwtidy in practice, as `bw serve` answers only bwtidy inside the container, but OpenSSF Scorecard counts it. | 2026-12-12 | The CLI asks for `2.5.0` or later |
| `tmp` 0.2.7 | `docker/bitwarden-cli/package.json` | Temporary files can end up outside their directory ([GHSA-52f5-9888-hmc6](https://github.com/advisories/GHSA-52f5-9888-hmc6), [GHSA-ph9p-34f9-6g65](https://github.com/advisories/GHSA-ph9p-34f9-6g65)). The Bitwarden CLI brings `external-editor`, which asks for ^0.0.33. It does not affect bwtidy in practice, but OpenSSF Scorecard counts it. | 2026-12-12 | `external-editor` asks for `0.2.6` or later, or the CLI drops it |
| `semver` 7.8.6 | `docker/bitwarden-cli/package.json` | A crafted version range can make its parser very slow ([GHSA-rfgr-cjwv-66j6](https://github.com/advisories/GHSA-rfgr-cjwv-66j6)). The Bitwarden CLI asks for 7.7.3, which has the flaw. It does not affect bwtidy, as the CLI never reads a version range with it. | 2026-12-20 | The CLI asks for `7.8.6` or later |
| `papaparse` 5.7.1 | `docker/bitwarden-cli/package.json` | Quoted fields in a crafted CSV file can make its parser very slow ([GHSA-2m3w-6mh6-8j3w](https://github.com/advisories/GHSA-2m3w-6mh6-8j3w)). The Bitwarden CLI asks for 5.7.0, which has the flaw. It does not affect bwtidy, as bwtidy never runs `bw import` (the only command that parses CSV with it). | 2026-12-23 | The CLI asks for `5.7.1` or later |
| `parse5` 8.1.1 | `docker/bitwarden-cli/package.json` | Crafted HTML can make its parser stop responding ([GHSA-wp8c-jm64-5g84](https://github.com/advisories/GHSA-wp8c-jm64-5g84)). The Bitwarden CLI brings `jsdom`, which asks for ^7.2.1. It does not affect bwtidy, as bwtidy never runs `bw import` (the only command that parses HTML with it). | 2026-12-23 | `jsdom` asks for `8.1.1` or later, or the CLI drops it |
| `katex` 0.18.2 | `tools/markdownlint/package.json` | A flaw elsewhere in a program can turn off its limits on untrusted input ([GHSA-238p-pmpm-9mq7](https://github.com/advisories/GHSA-238p-pmpm-9mq7)). markdownlint-cli2 brings `micromark-extension-math`, which asks for ^0.16.0. The tool never renders math, but OpenSSF Scorecard counts it. | 2026-12-11 | `micromark-extension-math` asks for `0.18.2` or later |

## What gets a row

A patch is one of these, and nothing else:

- an entry under `overrides` in a `package.json`
- a package that a Dockerfile raises with `apt-get install --only-upgrade`
- an entry of `override-dependencies` or `constraint-dependencies` under
  `[tool.uv]` in `backend/pyproject.toml` or `demo/pyproject.toml`

An ordinary update gets no row, as there is nothing to undo: a new version in a
lock file, a raised range or a new image digest. Try that first. A patch is for
a fix that an ordinary update cannot reach.

## Add a patch

Add the row in the same commit as the patch. The checks read the table, so its
cells have a fixed form:

- Package: the name in backticks, then the version exactly as the patch
  states it. A Debian package has no version, as the upgrade takes the newest.
  Packages with the same flaw and fix can share a row.
- Where: the file that holds the patch, in backticks.
- Why: the flaw in plain words with a link to its advisory, and what holds the
  package back.
- Added: the date (YYYY-MM-DD) the patch was added.
- Remove when: the condition, with the first fixed version in backticks as the
  last or only version there. When a later flaw needs a newer version, raise
  the patch and this version together.

The demo resolves its own lock file, so a Python patch may be needed in both
projects. Prefer a lower bound (`>=`) in `override-dependencies`, since an exact
version holds the package back.

## Remove a patch

Two checks say when a patch can go. Remove the patch and its row together, then
run `npm install` or `uv lock` in the project.

- `backend/tests/repo/test_patches.py` runs in `scripts/ci`. It fails when a
  patch has no row or a row has no patch. It also fails when a lock file holds
  a version older than the fix, or when every package that asks for an
  overridden npm package asks for a fixed version or none asks for it any more.
- `scripts/debian-patches` fails when a base image already has the fixed
  version of a Debian package. It needs docker and downloads the base image, so
  the CI job "debian patches" runs it when a Dockerfile, this page or the check
  itself changed.

So a bump of the Bitwarden CLI or of a base image that makes a patch
unnecessary fails its checks until the patch is gone.

Nothing says yet when a Python patch can go, as `uv.lock` does not record the
versions that packages ask for. To find out, remove it, run `uv lock` and see
whether the lock file still holds a fixed version.
