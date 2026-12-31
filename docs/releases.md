# Release notes

The versions of bwtidy follow [Semantic Versioning](https://semver.org) with
`-alpha.N`, `-beta.N` and `-rc.N` pre-releases. [Road to
1.0](explanation/road-to-1.0.md) says what the beta needs before 1.0.

## Unreleased

Changes on main that are not yet in a versioned Docker image.

- Run the Bitwarden CLI 2026.11.1 in the image
  ([#720](https://github.com/tnek213/bwtidy/pull/720))

## 1.0.0-beta.21

2026-12-31 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.21)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.20...v1.0.0-beta.21)

- Run the image's Bitwarden CLI with node-forge 1.5.0, which fixes flaws in
  how node-forge checks and issues certificates. They do not affect bwtidy, as
  the CLI never handles a certificate with node-forge
  ([#716](https://github.com/tnek213/bwtidy/pull/716))

## 1.0.0-beta.20

2026-12-29 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.20)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.19...v1.0.0-beta.20)

- Start the vault-only Compose deployment from a checkout whose config files
  only their owner can read
  ([#693](https://github.com/tnek213/bwtidy/pull/693))
- Keep the demo operator's uncounted key out of the demo's access log
  ([#696](https://github.com/tnek213/bwtidy/pull/696))

## 1.0.0-beta.19

2026-12-28 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.19)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.18...v1.0.0-beta.19)

- Tell the pinned and field columns in the vault grid apart by the names
  Item and Item fields
  ([#679](https://github.com/tnek213/bwtidy/pull/679))
- See the warning about an older Vaultwarden on servers older than 1.38.0, the
  release bwtidy is now tested with
  ([#692](https://github.com/tnek213/bwtidy/pull/692))

## 1.0.0-beta.18

2026-12-27 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.18)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.17...v1.0.0-beta.18)

- Make the demo's Start demo button stand out
  ([#616](https://github.com/tnek213/bwtidy/pull/616))
- Read on the demo's start page what refused and failed operations mean, and
  see its requests that bwtidy did not recognize grouped by channel and status
  ([#617](https://github.com/tnek213/bwtidy/pull/617))
- See the demo charts' legends stay on the same lines while you hover over
  them ([#618](https://github.com/tnek213/bwtidy/pull/618))
- Let the demo's operator leave their own visits out of the usage stats
  ([#619](https://github.com/tnek213/bwtidy/pull/619))
- Count a visitor who waits in a full demo once in its usage numbers
  ([#621](https://github.com/tnek213/bwtidy/pull/621))
- See the demo's time in use as a short list under its usage tiles, with the
  numbers about its server in a closed section
  ([#623](https://github.com/tnek213/bwtidy/pull/623))
- See a warning when your Vaultwarden server is older than the version bwtidy
  is tested with
  ([#625](https://github.com/tnek213/bwtidy/pull/625))
- Run the image's Bitwarden CLI with papaparse 5.7.1 and parse5 8.1.1, which
  fix flaws that do not affect bwtidy, as bwtidy never runs `bw import`
  ([#632](https://github.com/tnek213/bwtidy/pull/632))
- Check that the image builds bit for bit the same twice from the same commit
  ([#643](https://github.com/tnek213/bwtidy/pull/643))
- See the vault grid on AG Grid 37. Its row borders run straight past the
  pinned columns and a cell's tooltip opens above the cell. The name and
  template columns now have the group header Item and Rare fields has Rare
  ([#629](https://github.com/tnek213/bwtidy/pull/629))
- Skip the app bar with the link that the first Tab shows, and hear a docs
  picture's name when it opens larger
  ([#642](https://github.com/tnek213/bwtidy/pull/642))
- Use bwtidy and its docs in a window 320 pixels wide or zoomed to 400%. The
  app bar, the toolbars and the banners wrap onto more lines instead of
  running off the side. The Queue tabs stand in a column
  ([#644](https://github.com/tnek213/bwtidy/pull/644))
- See the edges of empty fields more clearly and read the result count and
  paths in the docs search in both color modes
  ([#647](https://github.com/tnek213/bwtidy/pull/647))
- Read the [accessibility statement](accessibility.md) on the docs site. It
  says what has been checked in the web UI, the demo and the docs. Report a
  barrier with the new Accessibility barrier form
  ([#648](https://github.com/tnek213/bwtidy/pull/648))
- See requests answered right after the gateway starts under their operations
  in the usage stats, not as unrecognized
  ([#650](https://github.com/tnek213/bwtidy/pull/650))
- Get an instant start on the demo again soon after the last visitor's demo
  ends while it was full
  ([#661](https://github.com/tnek213/bwtidy/pull/661))

## 1.0.0-beta.17

2026-12-22 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.17)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.16...v1.0.0-beta.17)

- Start one demo when you click Start demo twice or reload while it starts
  ([#595](https://github.com/tnek213/bwtidy/pull/595))
- See on the demo's start page how long the last demos were actively used in
  the browser, and how many started demos never loaded
  ([#596](https://github.com/tnek213/bwtidy/pull/596))
- See that the demo is starting after you click Start demo. If the demo is
  full, it tries again for up to 15 minutes while you keep the tab visible
  ([#599](https://github.com/tnek213/bwtidy/pull/599))
- Start the demo in about a second, as a session is kept ready
  ([#600](https://github.com/tnek213/bwtidy/pull/600))

## 1.0.0-beta.16

2026-12-21 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.16)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.15...v1.0.0-beta.16)

Use the new restore script for any backup made before 1.0.0-beta.16. It
fixes several attachments that share a name. Copy `docs/restore.py` from a
current bwtidy checkout into the restore directory of the unzipped backup and
replace any copy already there. A backup made before archived items were kept
must first go through [Migrate a backup made before archived items
were kept](restore.md#migrate-a-backup-made-before-archived-items-were-kept).

- Undo a restore of an archived item without moving the item to the trash.
  Thanks to @lexikin ([#565](https://github.com/tnek213/bwtidy/pull/565))
- Resume a vault restore when several attachments on an item share a name.
  The script compares their contents and uploads the missing copies. Thanks to
  @lexikin ([#566](https://github.com/tnek213/bwtidy/pull/566))
- Run the image's Bitwarden CLI with semver 7.8.6, which fixes a flaw that does
  not affect bwtidy, as the CLI never reads a version range with it
  ([#586](https://github.com/tnek213/bwtidy/pull/586))

## 1.0.0-beta.15

2026-12-13 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.15)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.14...v1.0.0-beta.15)

1.0.0-beta.15 stops bwtidy from opening in a frame. If you upgrade an
existing installation, nothing is migrated, but a dashboard or page that
embeds bwtidy in a frame shows an empty box until you open bwtidy in its own
tab or window instead.

### Security

- Keep a page on another port of the same host, or on a sibling subdomain,
  from showing bwtidy or the demo in a frame and steering your clicks in an
  unlocked vault, as advisory
  [GHSA-vrv7-6w2p-hppp](https://github.com/tnek213/bwtidy/security/advisories/GHSA-vrv7-6w2p-hppp)
  describes. bwtidy now refuses to open in a frame, so a dashboard that embeds
  it shows an empty box ([#554](https://github.com/tnek213/bwtidy/pull/554))

## 1.0.0-beta.14

2026-12-12 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.14)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.13...v1.0.0-beta.14)

- Read how bwtidy defends your vault in the new page
  [Assurance case](explanation/assurance-case.md), and who decides what in the
  project in [CONTRIBUTING.md](https://github.com/tnek213/bwtidy/blob/main/CONTRIBUTING.md#who-decides-what)
  ([#545](https://github.com/tnek213/bwtidy/pull/545))

## 1.0.0-beta.13

2026-12-12 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.13)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.12...v1.0.0-beta.13)

- Find the image's signed provenance attached to each GitHub release as
  `bwtidy-VERSION.intoto.jsonl`, so an image can be checked without asking
  GitHub ([#521](https://github.com/tnek213/bwtidy/pull/521))
- Run the image's Bitwarden CLI with multer 2.5.0 and tmp 0.2.7, which fix flaws
  that do not affect bwtidy, as its `bw serve` answers only bwtidy inside the
  container ([#516](https://github.com/tnek213/bwtidy/pull/516))

## 1.0.0-beta.12

2026-12-11 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.12)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.11...v1.0.0-beta.12)

- License bwtidy under the MIT license from this version on. Earlier releases
  keep the license they were published with
  ([#509](https://github.com/tnek213/bwtidy/pull/509))
- Become a release candidate with gates that do not count users. The beta
  needs 4 weeks without a release for data loss or a security fix, a restore
  drill and the OpenSSF Best Practices badge, as [Road to
  1.0](explanation/road-to-1.0.md) says
  ([#510](https://github.com/tnek213/bwtidy/pull/510))
- Read how bwtidy is made in a note: the first-run notice and the README now
  describe it as beta software made with AI and advise an independent export,
  without the warning tone ([#511](https://github.com/tnek213/bwtidy/pull/511))

## 1.0.0-beta.11

2026-12-09 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.11)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.10...v1.0.0-beta.11)

A backup made with 1.0.0-beta.10 holds the restore.py of that version, which
has both flaws. Before you restore from such a backup, copy `docs/restore.py`
from a current bwtidy checkout over the script in the unzipped backup. Backups
made with this version hold the fixed script.

### Security

- Restore a backup without an attachment's file name writing a file outside
  the restore folder, when someone who can edit a shared item gave the
  attachment a crafted name, as advisory
  [GHSA-jjr5-hrh6-75jv](https://github.com/tnek213/bwtidy/security/advisories/GHSA-jjr5-hrh6-75jv)
  describes ([#483](https://github.com/tnek213/bwtidy/pull/483))
- Restore a backup on Windows with the npm install of the Bitwarden CLI without
  an attachment's file name running a command, when someone who can edit a
  shared item gave the attachment a crafted name, as advisory
  [GHSA-m8fx-7hxq-6fvm](https://github.com/tnek213/bwtidy/security/advisories/GHSA-m8fx-7hxq-6fvm)
  describes ([#483](https://github.com/tnek213/bwtidy/pull/483))

## 1.0.0-beta.10

2026-12-09 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.10)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.9...v1.0.0-beta.10)

- Let bwtidy reach only your vault's server with the optional
  compose.vault-only.yaml, as Run bwtidy describes under Reach only your vault
  ([#461](https://github.com/tnek213/bwtidy/pull/461))
- Restore a vault from a backup with the restore.py script every backup now
  holds next to RESTORE.md. It asks its questions, checks that the account is
  empty and does every step after decrypting and unzipping, in place of the six
  programs the restore page had you save
  ([#462](https://github.com/tnek213/bwtidy/pull/462))
- See the unexpected errors of the last 7 days, or since the running version
  first showed up, in the demo's usage numbers, in place of the share that
  succeeded, which counted expected refusals as failures
  ([#472](https://github.com/tnek213/bwtidy/pull/472))
- Run an image with Debian's security fixes for glibc, on a newer base image
  that has them ([#475](https://github.com/tnek213/bwtidy/pull/475))
- Keep both attachments of an item whose file names differ only in case when
  you restore a backup on macOS or Windows, where unzipping merged them into one
  file and the restore uploaded its bytes for both
  ([#474](https://github.com/tnek213/bwtidy/pull/474))
- Restore attachments whose file names Windows does not allow, such as a:b.txt,
  with their own names and bytes from a backup unzipped on Windows, where they
  came back missing or with the bytes of another attachment
  ([#477](https://github.com/tnek213/bwtidy/pull/477))

## 1.0.0-beta.9

2026-12-08 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.9)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.8...v1.0.0-beta.9)

- Write secret edits queued before a master password change also when no old
  backup is left. The Queue asks for the earlier master password when an entry
  waits for it ([#412](https://github.com/tnek213/bwtidy/pull/412))
- Open the Select for merge tooltip of the column chooser to the left of its
  box, so it no longer catches the click on the next row's merge box
  ([#418](https://github.com/tnek213/bwtidy/pull/418))
- Keep queued edits pending, ready to commit again, when bwtidy cannot create
  the backup file (for example a backups folder it cannot write to), instead
  of failing them as interrupted
  ([#423](https://github.com/tnek213/bwtidy/pull/423))
- Read a calmer beta caution: each release upgrades in place from the one before
  ([#426](https://github.com/tnek213/bwtidy/pull/426))
- Read Refused instead of Failed in the demo's usage table, as the operations
  it counts there are mostly refusals and not errors
  ([#444](https://github.com/tnek213/bwtidy/pull/444))
- See the busiest moment of each day in the demo's usage chart, a bar per UTC
  day in place of a thin line per hour
  ([#445](https://github.com/tnek213/bwtidy/pull/445))
- See on the demo's start page how long the last demos were actively used:
  the shortest, the median, the average and the longest time
  ([#446](https://github.com/tnek213/bwtidy/pull/446))
- Hear "The write is done." with a screen reader after every write that ends,
  also a quick approve on the Queue page
  ([#447](https://github.com/tnek213/bwtidy/pull/447))

## 1.0.0-beta.8

2026-12-07 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.8)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.7...v1.0.0-beta.8)

1.0.0-beta.8 stops keeping your master password in the bwtidy note. If you
upgrade an existing installation, nothing else is needed: the first login
removes the master password from the note and turns on master password
re-prompt for it. After you change your master password, bwtidy asks for the
previous one so it can re-encrypt the older backups.

- Keep master password re-prompt on for the bwtidy note, so your vault apps
  ask for your master password before they show it
  ([#393](https://github.com/tnek213/bwtidy/pull/393))
- Keep no copy of your master password in the bwtidy note. The next login
  removes the note's password fields and clears the old values out of the
  note's password history. After you change your master password bwtidy
  asks for the previous one, so it can re-encrypt the older backups
  ([#399](https://github.com/tnek213/bwtidy/pull/399))

## 1.0.0-beta.7

2026-12-06 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.7)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.6...v1.0.0-beta.7)

1.0.0-beta.7 ships Debian's OpenSSL security fixes in the image. If you run
an older beta, pull 1.0.0-beta.7 or `latest`.

- See in the gateway's log why an account's worker stopped before it
  answered: its exit code and the last line it wrote
  ([#360](https://github.com/tnek213/bwtidy/pull/360))
- See what the demo's cookies are for again in a browser whose content blocker
  hid that text ([#361](https://github.com/tnek213/bwtidy/pull/361))
- Have the browser extension I still don't care about cookies accept bwtidy's
  cookie notice for you, in the web UI and the demo
  ([#362](https://github.com/tnek213/bwtidy/pull/362))
- Run an image with Debian's security fixes for OpenSSL, which its base image
  does not have yet ([#385](https://github.com/tnek213/bwtidy/pull/385))

## 1.0.0-beta.6

2026-12-05 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.6)
· [All changes](https://github.com/tnek213/bwtidy/compare/v1.0.0-beta.3...v1.0.0-beta.6)

1.0.0-beta.6 replaces 1.0.0-beta.4, whose image ran the Bitwarden CLI only as
root, so logging in failed, and 1.0.0-beta.5, whose image was published
without its check and provenance attestation. If you run 1.0.0-beta.4 or
1.0.0-beta.5, pull 1.0.0-beta.6 or `latest`.

- Get the release image checked after it is pushed and its provenance
  attestation again, which 1.0.0-beta.5 went without
  ([#351](https://github.com/tnek213/bwtidy/pull/351))

## 1.0.0-beta.5

2026-12-05 · Withdrawn on 2026-12-05, see
[1.0.0-beta.6](#100-beta6)

1.0.0-beta.5 replaces 1.0.0-beta.4, whose image ran the Bitwarden CLI only as
root, so logging in failed. If you run 1.0.0-beta.4, pull 1.0.0-beta.5 or
`latest`.

- Log in and run the demo on the image again. In 1.0.0-beta.4 the Bitwarden
  CLI failed for every user but root, so every login and every demo vault
  failed with it ([#345](https://github.com/tnek213/bwtidy/pull/345))

## 1.0.0-beta.4

2026-12-04 · Withdrawn on 2026-12-04, see
[1.0.0-beta.6](#100-beta6)

### Breaking changes

- Run a version or `latest` if you pulled the image as `main` or by a commit
  tag. Docker Hub now gets the image only for a release, as its version and
  `latest`, and the tag `main` and the commit tags are removed
  ([#246](https://github.com/tnek213/bwtidy/pull/246))

### Other changes

- Run an image with Debian's security fixes for the password tools (shadow)
  and the zstd library, which its base image does not have yet
  ([#324](https://github.com/tnek213/bwtidy/pull/324))
- Run the image's Bitwarden CLI with node-forge 1.4.4, which fixes a flaw in
  how node-forge 1.4.0 verifies signatures
  ([#322](https://github.com/tnek213/bwtidy/pull/322))
- See weekly start page views and demos started in the demo's Extra usage
  section. The demo stores only daily counts of start page views
  ([#318](https://github.com/tnek213/bwtidy/pull/318))
- Choose whether bwtidy and its demo may store cookies and remember choices
  in your browser before you log in. Set `BWTIDY_COOKIE_NOTICE=0` to skip the
  question
  ([#317](https://github.com/tnek213/bwtidy/pull/317))
- Read the demo's full usage chart legend and plain names for its web UI
  operations. The usage stats count MCP tool calls refused while MCP is off as
  failed
  ([#309](https://github.com/tnek213/bwtidy/pull/309))
- Modify and share bwtidy under the AGPL version 3 or (at your option) any
  later version. The About page and the image label now say so
  ([#308](https://github.com/tnek213/bwtidy/pull/308))
- See on the Types page when a save is about to take the archived bwtidy note
  out of the archive, as Bitwarden does for an account without premium, and
  keep the backups in step with it
  ([#301](https://github.com/tnek213/bwtidy/pull/301))
- Refuse the restore of an archived item of an account without premium and
  ask you to take it out of the archive first. The restore created a second
  copy of it, or took it out of the archive. A folder that still holds such an
  item is kept from being deleted, as with premium
  ([#300](https://github.com/tnek213/bwtidy/pull/300))
- Keep using your templates and backup settings after you archive the bwtidy
  note, also for an account without premium
  ([#276](https://github.com/tnek213/bwtidy/pull/276))
- Back up archived items in the trash of an account without premium
  ([#222](https://github.com/tnek213/bwtidy/pull/222))
- Build the image from a checkout made with a restrictive umask and still get
  RESTORE.md in every backup. The image now sets the mode of every file it
  copies in ([#297](https://github.com/tnek213/bwtidy/pull/297))
- Restore a backup into an account without premium with the right pairing and
  counts. The restore steps find the archived items that bw does not list, or
  stop with one line when they cannot. They name each attachment of a personal
  item that needs premium
  ([#267](https://github.com/tnek213/bwtidy/pull/267))
- Keep using your templates and backup settings after you archive the bwtidy
  note in another vault app
  ([#255](https://github.com/tnek213/bwtidy/pull/255))
- Name `BWTIDY_ALLOWED_SERVERS` and the entry in the error that stops the
  gateway when an entry is not the https URL of a host
  ([#268](https://github.com/tnek213/bwtidy/pull/268))
- Keep a folder that still holds an archived item in the trash of an account
  without premium from being deleted
  ([#281](https://github.com/tnek213/bwtidy/pull/281))
- Restore changes from older backups after using the
  [legacy archive migration](restore.md#migrate-a-backup-made-before-archived-items-were-kept)
  ([#250](https://github.com/tnek213/bwtidy/pull/250))
- Say clearly when a backup cannot download attachments of personal items
  because the account has no premium. Bitwarden lets only accounts with
  premium download them. Nothing is written, edits stay pending, and the
  reason is shown in the app also when the auto-commit hit it. Renew
  premium or move or remove those attachments
  ([#221](https://github.com/tnek213/bwtidy/pull/221))
- Say that a backup is damaged when one of its listings is malformed or one
  of its files does not read, instead of failing the restore with an
  unexpected error. The restore refuses it before anything is written
  ([#269](https://github.com/tnek213/bwtidy/pull/269))
- Run the Bitwarden CLI 2026.11.1 in the image
  ([#261](https://github.com/tnek213/bwtidy/pull/261))

## 1.0.0-beta.3

2026-11-27 · [GitHub release](https://github.com/tnek213/bwtidy/releases/tag/v1.0.0-beta.3)

1.0.0-beta.3 is the first release whose image builds Bitwarden's open source
CLI from source, and it replaces every earlier image. It also holds the
changes of 1.0.0-beta.2, which was never published. Your stored data needs no
migration from 1.0.0-beta.1: act on the breaking changes below, then pull the
new image and start it.

### Breaking changes

- Pull `1.0.0-beta.3` or `latest` if you run an earlier image. Every earlier
  image is withdrawn from Docker Hub: 0.1.0-alpha.1, 1.0.0-beta.1 and each
  `main` and commit tag from before this release. They carried Bitwarden's npm
  build of the Bitwarden CLI, which includes code under the Bitwarden License.
  The GitHub releases and tags of 0.1.0-alpha.1 and 1.0.0-beta.1 are withdrawn
  too, and their entries below stay as a record
  ([#195](https://github.com/tnek213/bwtidy/pull/195), [#197](https://github.com/tnek213/bwtidy/pull/197),
  [#231](https://github.com/tnek213/bwtidy/pull/231))
- Check `BWTIDY_MAX_PENDING`, `BWTIDY_MAX_WORKERS` and `BWTIDY_UID_BASE` in
  `.env` before you start the new image. The gateway now refuses to start when
  a number setting is not a whole number in its range, and the error names the
  setting ([#143](https://github.com/tnek213/bwtidy/pull/143))

### Other changes

- Run bwtidy with Bitwarden's open source build of the Bitwarden CLI, which
  the image now builds from Bitwarden's source
  ([#195](https://github.com/tnek213/bwtidy/pull/195))
- Point every worker at a Bitwarden CLI of your own with `BWTIDY_BW_BIN`.
  [Run your own Bitwarden
  CLI](explanation/bw-cli.md#run-your-own-bitwarden-cli) says how and what you
  take on ([#191](https://github.com/tnek213/bwtidy/pull/191))
- Use the web UI with a screen reader or a keyboard. The
  [accessibility statement](https://github.com/tnek213/bwtidy/blob/main/ACCESSIBILITY.md)
  says what works and how to report a barrier
  ([#166](https://github.com/tnek213/bwtidy/pull/166), [#167](https://github.com/tnek213/bwtidy/pull/167))
- Turn on [usage stats](reference/configuration.md#usage-stats) that stay on
  your machine with `BWTIDY_STATS=1`. They are off by default and kept on
  their own volume (`bwtidy-stats`)
  ([#96](https://github.com/tnek213/bwtidy/pull/96), [#174](https://github.com/tnek213/bwtidy/pull/174))
- Get organization items back in their folders and with their favorite marks
  when you restore a backup. The restore page promises only what a restore
  brings back ([#190](https://github.com/tnek213/bwtidy/pull/190))
- Create and convert secure notes through MCP with the type `note`, the name
  the MCP tools list them by
  ([#177](https://github.com/tnek213/bwtidy/pull/177))
- See a name clash in the attachment and folder dialogs and the template
  editor before you save. They compare names without regard to case
  ([#172](https://github.com/tnek213/bwtidy/pull/172), [#196](https://github.com/tnek213/bwtidy/pull/196))
- Run a demo of bwtidy against its own Vaultwarden, with limits on what its
  containers can reach and use. [Run a public demo](how-to/run-demo.md) says
  what a public one needs
  ([#47](https://github.com/tnek213/bwtidy/pull/47), [#147](https://github.com/tnek213/bwtidy/pull/147),
  [#149](https://github.com/tnek213/bwtidy/pull/149), [#151](https://github.com/tnek213/bwtidy/pull/151),
  [#164](https://github.com/tnek213/bwtidy/pull/164))
- Restore a vault from a backup on Windows with PowerShell
  ([#230](https://github.com/tnek213/bwtidy/pull/230))
- Refuse an email or a server too long for an account's directory name with
  a clear message, where the first login failed with an error before
  ([#227](https://github.com/tnek213/bwtidy/pull/227))
- Say in the docs and in the description of the MCP tool list_items that
  bwtidy shows only the items that are not archived
  ([#225](https://github.com/tnek213/bwtidy/pull/225))
- Find the archived items of an account without premium, with their
  attachments, in every backup
  ([#224](https://github.com/tnek213/bwtidy/pull/224))
- Restore a change of an item you archived since, which then stays archived,
  and keep a folder that still holds archived items from being deleted
  ([#220](https://github.com/tnek213/bwtidy/pull/220))
- Find archived items and their attachments in every backup, those in the
  trash too. A restore brings their attachments back
  ([#201](https://github.com/tnek213/bwtidy/pull/201))
- Run version 2026.11.0 of the Bitwarden CLI, which the image builds from
  Bitwarden's source ([#108](https://github.com/tnek213/bwtidy/pull/108))
- Read the usage stats with `bwtidy stats` in the container as the docs say.
  The image did not find the command before
  ([#209](https://github.com/tnek213/bwtidy/pull/209))

## 1.0.0-beta.1

2026-11-26 · Withdrawn on 2026-11-27, see
[1.0.0-beta.3](#100-beta3)

bwtidy is feature complete for 1.0 and enters its beta. From this version on,
a stored format changes only with a migration. [Road to
1.0](explanation/road-to-1.0.md) says what the beta needs before 1.0. If
bwtidy works for you, say so in the
[Works for me discussion](https://github.com/tnek213/bwtidy/discussions/16).

- Keep a new name for the bwtidy note with Keep this name, which the warning
  about a renamed note now offers next to Rename it back
  ([#21](https://github.com/tnek213/bwtidy/pull/21))
- Learn templates with datatypes in [Your first
  template](tutorial/template.md) and a cleanup by an AI agent over MCP in
  [Your first MCP-assisted cleanup](tutorial/mcp.md). Each tutorial builds on
  the one before
  ([#23](https://github.com/tnek213/bwtidy/pull/23), [#35](https://github.com/tnek213/bwtidy/pull/35),
  [#43](https://github.com/tnek213/bwtidy/pull/43))
- Restore a backup with only age, Python 3 and the Bitwarden CLI installed
  ([#19](https://github.com/tnek213/bwtidy/pull/19))
- Pull a smaller image, built on Debian 13 (trixie) with neither npm nor pip.
  Every image still has a signed provenance attestation
  ([#25](https://github.com/tnek213/bwtidy/pull/25), [#39](https://github.com/tnek213/bwtidy/pull/39))
- Count on a daily scan of the `latest` and `main` images for known
  vulnerabilities ([#20](https://github.com/tnek213/bwtidy/pull/20))

## 0.1.0-alpha.1

2026-11-25 · Withdrawn on 2026-11-27, see
[1.0.0-beta.3](#100-beta3)

The first release is a web UI and MCP server for a Bitwarden or Vaultwarden
vault. It shows the vault as one grid, normalizes field names and applies
templates. An AI agent can propose changes that you approve, with an encrypted
backup before every write.

How bwtidy was written and reviewed is in the
[README](https://github.com/tnek213/bwtidy#readme).
