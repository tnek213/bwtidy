# Contributing

Collaborators are welcome and appreciated. Bug reports, ideas, docs fixes and
code all help bwtidy grow in the open. To start on a new feature, open an
issue first ([Before you start on a feature](#before-you-start-on-a-feature)).

bwtidy has one maintainer for now. There is no promise of a review time or of a
change going in.

bwtidy is beta software. Its features are complete for 1.0, and behavior may
still change where a bug or feedback calls for it. A stored format (the
database, the bwtidy note, the backups, the settings) changes only with a
migration. [Road to 1.0](docs/explanation/road-to-1.0.md) lists what the beta
needs before 1.0.

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md). Report
behavior that breaks it to <tnek213.recollect098@slmail.me>.

## Who decides what

bwtidy has one maintainer, the owner of the GitHub account `tnek213` that holds
the repository. The maintainer makes every final decision and settles a
disagreement. A decision that changes how bwtidy works is made in the open, in
an issue, a discussion or a pull request.

These are the roles and what each does:

- The maintainer decides which features fit and keeps the architecture, the
  docs and the dependencies. They triage issues, review and merge pull
  requests and make the releases. They answer security reports as
  [SECURITY.md](SECURITY.md) says and enforce the code of conduct.
- A contributor reports bugs, asks for features and takes part in the
  discussions. A contributor may also propose a change in a pull request and
  comment on the proposals of others. Taking part needs no permission.
- AI agents work for the maintainer and follow [AGENTS.md](AGENTS.md). Their
  changes go through pull requests and the same checks as anyone's.

## Before you start on a feature

Discuss a new feature before you write it, in a "Feature request" issue or
under Ideas in the Discussions. Not every feature fits what bwtidy is for.
Talking first saves you work on a change that will not go in.

A bug fix or a docs fix can go straight to a pull request. For a docs
suggestion you do not write yourself, every docs page links to the "Docs
improvement" issue form with the page already filled in.

If a feature you want does not fit, you are welcome to fork. The license allows
it.

## Keep a pull request focused

Keep a pull request to one goal and make the smallest change that reaches it.
A person should be able to review all of it by hand. Leave out unrelated
cleanups, renames and reformatting, or open a separate pull request for them.
There can be exceptions, so say in the pull request why a change has to be
larger.

Contributions made with AI are welcome on the same terms. Read and understand
the whole change before you open the pull request, as you answer for it.

## Where to start

- [dev/README.md](dev/README.md) has the setup and the commands. It links to
  the dev stack with its own test vault ([dev/dev-vault.md](dev/dev-vault.md))
  and to the tests ([dev/testing.md](dev/testing.md)).
- [docs/architecture.md](docs/architecture.md) says where the code lives and
  how it fits together. A change follows it. Changing the structure itself is
  a proposal, so open an issue first.
- [AGENTS.md](AGENTS.md) has the rules every change follows, for people and
  agents alike.

Work only against the dev stack, never against a real vault.

A change to what a user sees updates the page under `docs/` that covers it, in
the same commit.

A new feature or a bug fix comes with a test that covers it, in the suite that
[dev/testing.md](dev/testing.md) names for that code.

### Checks

- Run `scripts/install-hooks` once after cloning. It installs a pre-push hook
  that runs the normal check tier on a push to main or a tag and the quick
  tier on a branch push. For a change to the UI it takes the docs screenshots
  again and commits those that changed
  ([dev/testing.md](dev/testing.md#the-pre-push-hook)).
- `scripts/ci` runs every fast check in parallel groups. It must pass before a
  change goes in.
- The quick tier checks only the areas a change touches. The deep tier adds
  the dev stack suites. [Testing](dev/testing.md#the-check-tiers) explains
  when to use each one.
- The CI workflow (`.github/workflows/ci.yml`) runs the groups on every push
  to main and every pull request.
- `scripts/ci --fix` fixes what markdownlint and ruff can.

### Markdown

markdownlint checks every Markdown file with the settings in
`.markdownlint-cli2.jsonc`. Wrap text by hand at 80 characters outside code
blocks, tables and headings.

The VS Code extension markdownlint (`DavidAnson.vscode-markdownlint`) shows
the same findings in the editor. It runs the repo's own rule (BWT001) only once
you trust the workspace.

### Code style

- Python follows PEP 8 in the form that Ruff's formatter and its pycodestyle
  rules give it, with lines of up to 100 characters. The rules are in
  `backend/pyproject.toml`.
- TypeScript is checked by the compiler in strict mode and linted by oxlint
  with the rules in `frontend/.oxlintrc.json`.
- Comments and the text a person reads follow the rules in
  [AGENTS.md](AGENTS.md).

`scripts/ci` runs Ruff and oxlint and fails when either reports an error. A
Ruff rule is switched off only for a named file, with a comment above the line
in `backend/pyproject.toml` that says why.

### Pull requests

The pull request template (`.github/pull_request_template.md`) holds the
checklist for a pull request.

A pull request with a user-visible change adds its bullet under Unreleased in
`docs/releases.md`, as [The release notes](dev/release.md#the-release-notes)
says. CI fails without it. For a change no user notices, the maintainer gives
the pull request the label `no release note` instead.

The bullet of a contributor's pull request thanks them by their GitHub name.
Add the thanks to your bullet yourself or leave it to the maintainer.

### Dependencies

Dependencies change only through the lock files:

- `backend/uv.lock`, with `uv lock` or `uv add` in `backend/`, and then
  `demo/uv.lock` with `scripts/demo-lock`
- `frontend/package-lock.json`, `docker/bitwarden-cli/package-lock.json` and
  `tools/markdownlint/package-lock.json`, with `npm install` in that folder

The changed lock file goes into the change. Every build and test uses the lock
files locked and fails when one is out of date. `scripts/update-deps` updates
every dependency within its declared range and lists the updates beyond it.

The image builds the Bitwarden CLI from the source that
`docker/bitwarden-cli/source.json` pins. To move to a new CLI version:

1. Set the version in `docker/bitwarden-cli/package.json`.
2. Run `npm install` in `docker/bitwarden-cli/`.
3. Run `scripts/update-deps --cli-pin`. It sets the tag and the commit in
   `source.json` and the version in the docs.

[AGENTS.md](AGENTS.md) has the details.

### The Best Practices answers

`.bestpractices.json` in the repo root answers the criteria of the
[OpenSSF Best Practices](https://www.bestpractices.dev) badge. The badge's
project page takes its answers from this file. Each criterion has a status
(`Met`, `Unmet` or `N/A`) and a justification that links its evidence. A change
that makes one of these answers false updates the file in the same change.
`backend/tests/repo/test_bestpractices_json.py` checks its format and that
each link into the repo names a file that exists.

## Commits

Write commit messages as <https://cbea.ms/git-commit/> describes:

- The subject line is in the imperative mood ("Add", "Fix", "Explain") and
  capitalized, without a period at the end. It has about 50 characters and at
  most 72.
- A body comes only when the change needs more detail or its motivation
  explained. Leave a blank line after the subject and wrap the body at 72
  characters. It says what changed and why. The diff shows how.

bwtidy does not use Conventional Commits. A subject has no `feat:`, `fix:` or
other prefix.

### Your email address

A commit shows its author's email address. Once the commit is on main the
address stays in the public history for good. If you would rather hide yours,
you can commit with your GitHub noreply address. GitHub's guide
[Setting your commit email address][commit-email] shows how. The choice is
yours.

[commit-email]: https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address

### Signed commits

Sign your commits if you can (SSH or GPG) so GitHub shows them as Verified.
GitHub's guide [Signing commits][signing-commits] shows how to set it up.

To sign the commits you already made on your branch:

1. Run the command below. In a fork, name the remote that points to
   tnek213/bwtidy in place of `origin`.

   ```sh
   git rebase --exec 'git commit --amend --no-edit -S' origin/main
   ```

2. Push the branch again with `git push --force-with-lease`.

A pull request whose commits are all signed is merged with a merge commit. Your
commits land on main unchanged, with their own hashes. You may also squash your
work into one signed commit yourself, which then lands as it is.

Main accepts only signed commits, so a pull request with an unsigned commit
cannot keep its commits. Its page shows "Merging is blocked" with "Commits must
have verified signatures", which is expected. The maintainer squashes it into
one commit instead, and GitHub signs that commit.

[signing-commits]: https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits

## License of your contribution

bwtidy is licensed under the MIT license (`LICENSE`). By opening a pull
request you agree that your contribution is published under that license. You
confirm that you have the right to submit it.

## Reporting a bug or asking for a feature

Open an issue and pick a form, "Bug report" or "Feature request". Never paste
vault contents, secrets, tokens or backups into an issue. Describe them
instead.

## Reporting an accessibility barrier

A barrier for a person with a disability is a bug. Open an issue with the
"Accessibility barrier" form. [ACCESSIBILITY.md](ACCESSIBILITY.md) says what
has been checked and lists what is known.

## Reporting a security issue

Do not open an issue. Follow [SECURITY.md](SECURITY.md).
