# Security policy

bwtidy is beta software made with AI, and it changes the contents of a
password vault. [README.md](README.md) has a note on how it is made.

There is no support promise. A vulnerability report gets its first answer
within 14 days. A fix and other reports have no fixed time.

## Supported versions

Only the newest release and the `main` branch.

## Automated security checks

- CodeQL scans Python and JavaScript or TypeScript code as well as GitHub
  Actions workflows. It runs weekly and on pull requests.
- Ruff's flake8-bandit rules lint the Python code on every pull request.
- The pattern engine reads untrusted patterns. Atheris fuzzes it on every
  change to it and weekly.
- The OWASP ZAP baseline passively scans the demo stack's web UI weekly. It
  spiders the demo and reports what it sees, without attacks.
- Dependabot proposes weekly version updates for uv and npm as well as Docker
  images in Dockerfiles and Compose files. It also updates GitHub Actions and
  opens security updates for vulnerable dependencies. A version update waits a
  few days after a release (a week for uv, npm and GitHub Actions, 60 days for
  the Bitwarden CLI), while security updates come at once.
- GitHub secret scanning looks for exposed credentials. Push protection blocks
  pushes that contain supported secrets.
- Docker Scout scans the latest published image daily and sends findings with
  available fixes to GitHub code scanning.
- Trivy checks the Dockerfiles for misconfigurations on every change to them
  and weekly. Its findings are in GitHub code scanning.
- Semgrep CE scans the Python and TypeScript code and the Dockerfiles with
  community rules on every change to them and weekly. Its findings are in
  GitHub code scanning.
- OpenSSF Scorecard rates the repo's security practices weekly and on every
  push to main. Its findings are in GitHub code scanning and its score is
  public.
- Each published image includes signed build provenance and a software bill of
  materials (SBOM). They identify the source commit and the image components.
- GitHub Actions workflows pin external actions to commit SHAs so an upstream
  tag change cannot alter the code they run.
- GitHub's rules for `main` require a pull request and a passing `ci` check as
  well as signed commits.

The required `ci` check fails on Semgrep CE findings of severity `ERROR` and
Trivy config findings of severity `HIGH` or `CRITICAL`. See [Security scanners
in CI](dev/testing.md#security-scanners-in-ci) for which scanners only report
findings and why.

## The Bitwarden CLI

The image runs the open source build of the Bitwarden CLI, built from
Bitwarden's source without changes. A new release of the CLI is followed by a
bwtidy patch release, usually within a few weeks. A vulnerability in the CLI or
in the packages it brings along is Bitwarden's to fix: report it to Bitwarden.

## Verifying the image

Every image on Docker Hub carries a signed build provenance attestation, which shows
that GitHub Actions built it from a given commit of this repository. Check it
with the GitHub CLI:

```sh
gh attestation verify oci://docker.io/tnek213/bwtidy:latest --owner tnek213
```

From the next release on, the same attestation is also attached to each GitHub
release as `bwtidy-VERSION.intoto.jsonl`. Download it from the release and
check the image of that version against it, without asking GitHub for the
attestation:

```sh
gh attestation verify oci://docker.io/tnek213/bwtidy:VERSION --owner tnek213 \
  --bundle bwtidy-VERSION.intoto.jsonl
```

## Scanning the image

Docker Scout scans the newest release (`latest`) every day, and each known
vulnerability that an update fixes becomes a code scanning alert in this
repository. It is the same data as the Scout view on Docker Hub, which also
lists the vulnerabilities that have no fix yet.

## Reporting a vulnerability

Report it privately through GitHub's private vulnerability reporting:
<https://github.com/tnek213/bwtidy/security/advisories/new>

Never report a vulnerability in a public issue or a pull request.

Never put vault contents, secrets, tokens or backups in a report. Describe
them instead, and say which version you ran (the About page shows it).

## How a report is handled

A report gets its first answer within 14 days. The maintainer confirms the
vulnerability in a draft security advisory, which only the maintainers and the
reporter see. The fix comes in a new release whose release notes list the
advisory under Security. The advisory is published with that release and
names its severity, the versions it affects and the version that fixes it.
