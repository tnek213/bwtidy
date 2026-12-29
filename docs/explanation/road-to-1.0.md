# Road to 1.0

This page is the plan from the beta to 1.0.

The beta started with 1.0.0-beta.1. bwtidy is feature complete for 1.0, and
the beta is for finding bugs and for feedback from real vaults. From the beta
on, every stored format changes only with a migration. That covers the
database and the bwtidy note as well as the backups and the settings.

```graphviz alt="A new beta comes with each fix and each new release of the Bitwarden CLI. The beta becomes a release candidate once the gates below hold. The release candidate becomes 1.0.0 after 4 weeks with no serious bug, counted from the release candidate."
digraph {
  rankdir=LR
  nodesep=0.4
  ranksep=0.7
  fontname="sans-serif"
  node [fontname="sans-serif" fontsize=13 shape=box style="rounded,filled" fillcolor="#ffffff" color="#5c6bc0" margin="0.14,0.08"]
  edge [fontname="sans-serif" fontsize=12 color="#455a64"]
  beta [label="Beta\n1.0.0-beta.N" fillcolor="#e8eaf6"]
  rc [label="Release candidate\n1.0.0-rc.N"]
  final [label="1.0.0" fillcolor="#f1f8e9" color="#558b2f"]
  beta -> beta [label="  a fix or a new\n  Bitwarden CLI release"]
  beta -> rc [label="the gates\nhold"]
  rc -> final [label="4 weeks with\nno serious bug"]
}
```

A new beta (1.0.0-beta.2, 1.0.0-beta.3 and so on) comes whenever something is
fixed or the Bitwarden CLI has a new release. The gates do not count users,
since a number of users may never be reached and a long beta keeps people
away. The beta becomes a release candidate when all of these hold. A ✓ marks a
gate that is already done.

- 4 weeks in a row with no release that fixes a bug which lost or damaged
  vault data. The same weeks have no release with a security fix of bwtidy
  itself or of a dependency that affects bwtidy in practice. A security fix
  closes a flaw that let someone reach or harm your vault or account, your
  credentials or personal data or the host when they otherwise could not
  (the full rule in `dev/release.md` excludes changes to logs or usage stats
  alone).

    The weeks start again with each such release. For now they count from
    [1.0.0-beta.16](../releases.md#100-beta16) of 2026-12-21, which fixed a
    vault restore that left out an attachment. If no such release comes before,
    the gate holds on 2027-01-18.

- On the day the beta is to become a release candidate:

    - no open security advisory of bwtidy
    - no open Dependabot or code scanning alert of high or critical severity
    - no open serious bug

- A restore drill. The maintainer restores a backup made by bwtidy with the
  steps of [Restore a vault from a backup](../restore.md) into a fresh
  Bitwarden account and into a fresh Vaultwarden account. That page notes the
  release the drill was done with.
- ✓ bwtidy holds the passing badge of the [OpenSSF Best
  Practices](https://www.bestpractices.dev) program. Earned on 2026-12-12 as
  [project 18031](https://www.bestpractices.dev/en/projects/18031).
- ✓ An upgrade from one beta to the next that goes through a migration and is
  tested. Done with the upgrade from 1.0.0-beta.3 to
  [1.0.0-beta.4](../releases.md#100-beta4), which migrates the usage stats
  file to its version 2.

The release candidate becomes 1.0.0 after 4 weeks with no serious bug,
counted from the first release candidate. The
[Works for me discussion](https://github.com/tnek213/bwtidy/discussions/16)
stays a place for feedback, and no gate depends on it.

The release notes of 1.0.0 repeat every bullet of the betas and release
candidates with their thanks to contributors. Once 1.0.0 is out, each beta and
release candidate is removed when it is 60 days old. One that is already older
is removed at once. Removing a version deletes:

- its git tag
- its tag and image on Docker Hub
- its section in the release notes

Until then its bullets appear twice in the release notes.
