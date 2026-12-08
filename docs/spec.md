# bwtidy specification

This file is being folded into the [user docs](index.md) and the
[architecture](architecture.md).

## Grid

[The web UI](reference/ui.md#vault) says what the Vault page shows and what
each control does. These are its parts:

- the [toolbar](reference/ui.md#toolbar) with its filters and chips
- the [cells](reference/ui.md#cells) and what their look tells
- the [cell menu](reference/ui.md#cell-menu)
- the [header menu](reference/ui.md#header-menu) with Manage folders
- the [selection bar](reference/ui.md#selection-bar)
- [New item](reference/ui.md#new-item)

[Show or hide columns](how-to/show-hide-columns.md) covers the column chooser
of the Columns button. [Rename an attachment](how-to/rename-attachment.md)
covers Rename attachments, and [Change log](reference/ui.md#change-log) covers
the Change log page. These are the rules behind them:

- The vault in RAM loads only the items that are not archived (`GET
  /list/object/items` without `archived=true`), so the grid, the search and the
  MCP tools never show an archived item. `bw serve` lists archived items only
  when asked. The backups hold them in `raw/archived.json`. Showing them is
  planned after 1.0.
- The grid is AG Grid Community. Column groups, a pinned `name` column and
  hiding columns are all in its free tier.
- A column exists for every coordinate that some item has a value in.
  `favorite` and `reprompt` are always there, so any item can be made a
  favorite or get reprompt from the grid.
- A false value counts as empty for Hide empty columns and for a header's
  count, while a masked secret counts as present. The count in a header's
  tooltip is over every item of the vault and not over the shown rows.
- The search keeps the rows where every word is in some text cell, but never
  a secret cell. Search, filters and every write work on the vault values and
  never on the queued ones.
- The user edits in the grid directly, and every edit is one `POST
  /api/queue` (see [How edits are saved](explanation/edits.md)). An edit
  would feel slow if it waited for the sync and the backup and then for the
  write and the reload. A dialog closes as soon as it is sent and nothing
  waits for the answer.
- On a conflict (409) nothing is queued. The reloaded grid marks the rows of
  the items that changed elsewhere. It also marks the cells whose shown value
  differs from before the reload.
- Masked cells are never marked because their change cannot be seen. Nor is
  `revisionDate`, which always differs. The marks stay until the next
  accepted edit. The comparison is a pure module
  (`frontend/src/shared/conflicts.ts`) so that other writers can reuse it.
- `type` changes only through the convert mapping (see Templates).
- The dialogs offer all of the vault's organizations and collections, also
  those that no item is in yet. Otherwise the first item could never go there.
  `GET /api/grid` carries them as `organizations` with one `{name,
  collections}` per organization.
- `GET /api/grid` carries the folders as `folders` with one `{id, name, items,
  trashedItems}` per folder, sorted by name. An organization with no
  collections cannot take an item because a write needs at least one
  collection. So the dialogs offer it disabled.
- A field in a secret column that is not hidden keeps its type (see Writes,
  `setLeaf` and field types). Its dialog sends no `fieldType` and says
  that the value is stored as plain text that an agent can read. A boolean
  field gets a checkbox, and a linked field gets no dialog.
- Generate new value and Generator settings for this item are offered only on
  `login.password` of a login and on a hidden custom field. They are never
  offered on a text, boolean or linked field of the same column or on the
  tool note.
- A cell that cannot hold a value (`unavailableReason` in
  `frontend/src/grid/editing.ts`) takes no edit, and its tooltip says why.
  The read-only columns, the tool note and a cell with an agent's proposal
  are not such cells and keep their own message. This is judged on the vault
  values.
- The tool note's row is read-only with every cell menu action disabled and
  no checkbox (see The tool note).
- New item queues a `createItem`. A filled secret input goes in
  `secretValues` and only there. The values stay in the dialog's state. No query
  key, log or storage holds them.
- That a template's field must be filled and match its format is the dialog's
  block alone. `POST /api/queue`, MCP and grid edits are not blocked. MCP may
  also leave a template's fields blank. A refused format check blocks nothing.
  That happens when a datatype went away or broke.
- Move to trash on a selection queues one `trashItem` entry per item in one
  `POST /api/queue`. So the auto-commit writes them as one batch with one
  backup. Moving to the trash is the only action on a selection.
- The ticks clear whenever a search or filter changes which rows are shown.
  So a row that is no longer shown is never part of an action.
- The column `rareFields` is no field of the vault, as bwtidy computes it.
  Custom fields can go in it. So can the built-in slots of `login` and `card`
  as well as those of `identity` and `sshKey`. The other columns never go in.
- An item uses a custom field when it has the field, also with an empty
  value. It uses a built-in slot only when the slot holds a value, since every
  item of a type has all of its type's slots.
- A column goes in when between 1 and N items use it. N is `rareFieldsMax`
  (see Settings). The count is over every item but the tool note and not over
  the shown rows, so the set does not change with a filter.
- The rare fields cell shows the vault values rather than the queued ones. A
  secret in it sits behind the same reveal as a masked cell.
- The name cell's suffixes for columns out of view are entries of
  `NAME_SUFFIXES` in `frontend/src/grid/nameSuffix.tsx`. Each entry has the
  column id it stands for and a function that renders it for a row.

### Queued changes in the grid

- Queued changes show in the grid as if they were done. They come from the
  pending queue that the app polls anyway. When several pending entries change
  one cell the newest (highest id) is shown.
- A secret queued value stays masked and has no reveal, as it is not in the
  vault yet. A column that only exists in a queued change gets a column in its
  group. That column is secret when the queued value is masked. An entry with
  a `diffError` changes nothing in the grid.
- Cells with an agent's proposal are read-only until it is approved or
  rejected. Cells with the user's own unsaved edits stay editable, and the
  editor starts from the queued value.
- Several unsaved edits of one cell get no conflict note. A commit checks a
  later one against bwtidy's own write before it.

### The Change log page

- The page lists `GET /api/change-log` and `GET /api/backups` as one list. A
  backup is taken before the write that names it, so it sorts right under
  that write's row. With any filter only the backups that a shown change row
  names are listed.
- A row has Restore when its result is `ok` and its backup still exists and
  it names an item or a folder. The rows of the tool note are the exception.
  Restore asks `GET /api/restore-plan` and queues the plan's operation like
  every UI edit.
- The Items filter is sent as the ids of the items whose names match. Above
  100 items it does not filter and asks for more of the name, as the ids
  would not fit in a URL.
- The Diff report lists what the shown change rows did, but never a value.
- The Source, Result and Operation columns show labels for display only. The
  API and SQLite keep the raw values. The kind stays visible beside its
  label, because the kinds are the vocabulary of the API and the MCP tools.
  So the user and the agent see the same words.
- The labels are in `frontend/src/shared/operationLabels.ts` and
  `frontend/src/changelog/rows.ts`. The rows that the filters keep come from
  `useFilteredChangeLog` (`frontend/src/changelog/filters.ts`).

### Password managers

Password managers are invited only on the account form, the unlock and the
vault login. That holds for Bitwarden and 1Password as well as LastPass,
Dashlane and the browser's own manager. Inside the app every input edits
vault data. So every other input carries `autocomplete="off"` and the opt-out
attributes that the managers honor:

- `data-bwignore`
- `data-1p-ignore`
- `data-lpignore`
- `data-form-type="other"`

The other inputs are those on the pages and in the dialogs, the selects and
autocompletes and the grid's own cell editors. A cell editor that AG Grid
builds itself gets the attributes in the same moment its input enters the
page, before any other script runs.

A secret input is a text input masked with CSS until "Show what I type". The
CSS is `-webkit-text-security: disc`, which Chromium and Firefox both honor.
Secret inputs include the secret dialog, a hidden value in Add field, the
secret inputs of New item and the earlier master password fields. They skip
spell check, autocapitalization and autocorrect. Password managers see a
text field.

## Light and dark mode

The choice (see [Color mode](reference/ui.md#color-mode)) is one setting per
browser that every account shares. Light and Dark are stored in the cookie
`bwtidy_color_mode` as `light` or `dark`, and any other value counts as no
cookie. System is no cookie. Choosing it deletes the cookie. The browser's
`prefers-color-scheme` then decides, also when it changes while the page is
open.

The page sets the cookie itself with `Path=/` and `SameSite=Lax` for one year,
plus `Secure` on https. So a small script in `index.html` can read it before
the first paint. The gateway passes it on to the worker with the other cookies
and nothing reads it there.

The login pages follow the same setting, and so does the grid. AG Grid gets
its color scheme, and the colors made for a white background have a dark
variant.

## Paragraph width

Paragraphs of running text are at most 75 characters wide (`75ch`) on every
page and in every dialog. Their lines are balanced, which means ragged right
with the breaks chosen for the whole paragraph. Tables, the grid and forms
keep their width.

Words are never hyphenated and the text is never justified. Balanced
ragged-right lines read better than `text-wrap: pretty`, hyphenation or
justified text. The breaks do not change the text, so copying a paragraph
gives the same words with the same spaces.

A dialog's description text gets the width but not the balancing. An alert
that holds running text follows the same rule and shrinks to its text. An
alert with a short message keeps its width.

## Settings

[Settings](reference/ui.md#settings) describes the Settings page. These are
what it stores:

- The date and time format is in the `settings` table (key `date_format`). So
  it belongs to the account and follows it to every browser. Its values are
  `system` and `iso` as well as `europe`, `europe-dots` and `usa`.
- Every date and time that the UI shows follows the format in the browser's
  time zone. Date fields are our own because the browser's date field shows
  its own order whatever the choice. The UI shows System until the choice has
  loaded and when it cannot be loaded.
- Hide bwtidy's own note is in the `settings` table (key `hide_tool_note`,
  stored as `1` or `0`). It is per account and off by default (see The tool
  note).
- The N of the Rare fields column is in the `settings` table (key
  `rare_fields_max`) with the number as text. It is per account. It is set in
  the column's header menu and is 0 (off) until it has loaded.
- The layout is one per browser that every account shares. It is in
  localStorage under `bwtidy.layout`, and any other or missing value is
  normal. Every read and write is wrapped. So no storage reads as normal, and
  a failed write still changes the page.
- Compact shrinks the theme's spacing to 5 px instead of 8 and makes the app
  bar's toolbar dense. Nothing else changes, and the grid keeps its row
  height. The layout is read before the first render.
- `GET /api/settings/display` answers `{"dateFormat": ..., "hideToolNote":
  ..., "rareFieldsMax": ...}`. A stored format that it does not know reads as
  `system`. A missing or unknown `hide_tool_note` reads as `false`. A missing
  or unknown `rare_fields_max` (no whole number from 0 to 99) reads as 0.
- `PUT /api/settings/display` takes any of the three and answers like the
  `GET`. It saves only what it got, so changing one never resets the others.
  These get 422:
    - an unknown format
    - a `hideToolNote` that is not a boolean
    - a `rareFieldsMax` that is not a whole number from 0 to 99, which must be a
      JSON integer and not a string or a boolean
    - a field set to null
    - a body with none of the fields
- The password generator's default lives in the tool note. Its routes are
  there too (see The tool note, The `generator` section).

### Deleting data

[Settings](reference/ui.md#settings) says what the two buttons delete and
keep. Both act on the logged in account alone.

- "Delete my data" removes every backup (the newest one too) and every change
  log row. It also removes the backup fingerprints and every queue entry that
  is no longer pending.
- "Delete my account" does all of that and then logs the CLI out. The
  gateway then deletes the account directory and its directory under the
  backups root (see
  [Accounts and their directories](architecture/gateway.md#accounts-and-their-directories)).
- With pending entries the caller chooses. Write first commits the pending UI
  entries like Commit now and then deletes. A failed commit deletes nothing.
  Drop deletes the pending entries too.
- Pending MCP proposals cannot be written without approval. With Write first
  they stay pending for Delete my data. A backup that a pending restore
  proposal still needs stays too. Delete my account always drops the pending
  MCP proposals, since the account goes.
- The deletion refuses with 409 `a write is running, try again` while a
  commit or a direct write runs. Otherwise it takes the queue's lock and then
  the write path's, in the order that a commit takes them in. It holds both
  while it deletes with the backup keeper stopped. So no write starts
  meanwhile and nothing is half deleted.
- `POST /api/account/delete-data` needs the session cookie (401 without it)
  and the header `X-Bwtidy-Request: 1` (403 without it), like `POST
  /api/bw-logout`. It takes `{"pending": "write" | "drop" | null}`. These are
  its answers:
    - 409 `{"pending": N, "mcpPending": M}` when entries are pending and
      `pending` is null
    - 409 with the failure when Write first could not write
    - 409 `{"detail": ...}` while a commit is running
    - otherwise 200 `{"backups": ..., "changeLog": ..., "queue": ...,
      "keptBackups": [...]}` with the counts deleted and the backups kept for a
      pending restore proposal
- `POST /api/account/delete` takes the same body and answers the same 409s.
  On success it deletes everything, with Write first the pending MCP
  proposals too. Then it writes the marker `app/delete-requested` and logs the
  CLI out. It ends the session the way `POST /api/bw-logout` does. So the
  worker exits and the gateway deletes the account.

## About

[About](reference/ui.md#about) and [More actions](reference/ui.md#more-actions)
describe the About page and the More actions menu.

- bwtidy follows Semantic Versioning 2.0.0 with MAJOR.MINOR.PATCH. Its
  pre-releases are `-alpha.N`, `-beta.N` and `-rc.N`. The version is
  `1.0.0-beta.1`, and everything a person sees uses that spelling. [Road to
  1.0](explanation/road-to-1.0.md) has the stages and what each one promises.
- `backend/pyproject.toml` holds the version in Python's spelling
  (`1.0.0b1`), which Python packaging requires. It is the only place where
  the version is written by hand. The backend reads it from the installed
  package metadata. It spells the version the semver way in
  `bwtidy/version.py` (`semver`), which is the one conversion.
- `frontend/package.json` repeats the version in semver's spelling, though
  nothing reads it. The lock files carry generated copies. `scripts/ci` fails
  when one of them differs from pyproject's. It also fails when the release
  notes (`docs/releases.md`) have no entry for the version or break their
  format (`dev/release.md`, The release notes), because every release tells
  its users what it brings in a form they can scan.
- The image knows the commit it was built from as the committer date (YYMMDD)
  and the short git hash with a space between, like `261028 f2f4299`. It
  comes from the build arg `BWTIDY_COMMIT`, which is empty without it since
  the build context has no `.git`. `scripts/dev-vault up` adds `-dirty` for
  uncommitted changes.
- `GET /api/health` answers `{"status": "ok", "version": "<version>
  (<commit>)"}`, or the version alone without a commit. So the user knows
  which build they test.
- The page links the source code because of section 13 of the AGPL. Whoever
  uses the running service can get its source. Every link to the source or
  the license points into the repo.
- Works for me is a link only and no button. bwtidy sends nothing anywhere
  (no telemetry), and the user decides what to post. Its URL is
  `WORKS_FOR_ME_URL` in `frontend/src/about/links.ts`.
- Every direct dependency has an entry under Thanks in
  `frontend/src/about/credits.ts` with the license that its package names.
  The direct dependencies are the `dependencies` of `frontend/package.json`
  and of `backend/pyproject.toml` and the packages bundled in the docs. The
  tools that bwtidy is built and tested with stand beside them.
- The table of every package comes from `frontend/src/about/thirdParty.json`.
  `scripts/third-party` writes it from the lock files and the packages
  bundled in the docs, and it is committed.
  These are the packages it holds:
    - from npm every package of `frontend/package-lock.json` that is not a dev
      package, with the project itself left out
    - from PyPI every package that `uv export --no-dev` names, with one for
      another platform (like `pywin32`) left out
    - the packages whose files the repo holds as they are, which no lock file
      names (`BUNDLED` in the script). That is IBM Plex Mono, the code font of
      the docs site, in `docs/assets/fonts/ibm-plex-mono/` with its license.
    - `zensical-ui` from the dependency group `docs`, the theme of the docs
      site that the image serves at `/docs/`
    - the npm packages that the theme's script bundles and each of its icon
      sets that the site draws
- An icon set comes with `zensical-ui` as its ecosystem and the version of
  `zensical-ui`. Its license comes from the script's table of the sets'
  license files. The site draws a set when the theme's stylesheets or scripts
  embed one of its icons or when `zensical.toml`, `overrides/` or a page names
  one. The rest of the group `docs` (the Zensical builder and `resvg-py`)
  only builds the site and is left out.
- A PyPI package's license comes from the installed metadata. That is
  `License-Expression` or else a License classifier that names one license.
  For a package whose metadata names none it comes from the script's
  overrides. A license that the script cannot tell is an error that names the
  package.
- Each entry is `{name, version, ecosystem, license, direct}`, sorted by name.
  `scripts/ci` fails when the file differs from what the script would write.
  The Bitwarden CLI and the packages it brings along are named beside the
  table. Bitwarden, Inc. licenses them under its own terms.

## Normalizing

[Header menu](reference/ui.md#header-menu) and [Cell
menu](reference/ui.md#cell-menu) say how a user renames and merges.

- Rename a custom field across every item that has it with `renameField`. It
  takes `from` and `to` along with the items. Every field of that name in an
  item is renamed, and its type and position are kept. An item that already
  has a field named `to` is a merge conflict (409 with `mergeConflicts`),
  because that is a merge.
- Merge columns with `mergeColumns`. It takes `sources` and `target` with the
  items. Its `resolutions` map an item id to the column to keep.
- Items with values in more than one of the merged columns are listed for a
  manual choice instead of being overwritten. Without a resolution the answer
  is 409 with `mergeConflicts` (the item id and the columns holding values)
  and nothing is written. The UI sends a merge without choices first. It asks
  per listed item and sends the merge again with the choices.
- A resolution is read only where it is needed. Values not kept are removed.
  A field that moves into a field the item lacks is renamed in place, so it
  keeps its type and position.
- A merge into a built-in slot is allowed when the item's type has that slot.
  An example is `fields.username` into `login.username`. For other types it is
  a type conversion (see Writes) and goes through the template mapping UI. The
  merge is then a 422 that says so.
- Near-duplicate hints group column names that are equal after case folding
  and trimming whitespace. `GET /api/near-duplicates` lists the groups of field
  columns with their `key` and `columns`.
- Merge item into item moves chosen leaves of item A into item B and then
  trashes A. It is `mergeItems` with the mapping `{target column: source
  column}`. The tool note is never A. Values that are not moved stay in A, so
  they are in the trash and the backup.
- `mergeItems` takes `append` with the target list columns (`login.uris`) that
  keep B's entries and get A's entries added instead of being replaced. B's
  URIs come first and then A's URIs that B lacks, each with its own match
  setting.
- A column in `append` that is not a list column or not in the mapping is
  a 422. The UI appends by default, while the MCP tool `propose_merge_items`
  always replaces.
- The secret rule applies, so no merge may move a secret into a non-secret
  coordinate. A new field made by a move gets the type of its source, so a
  hidden value stays hidden.
- `bw` itself adds `<name>: <value>` to the password history for every hidden
  field that an edit renames, changes or removes. It keeps at most 5 entries.
  So a rename or merge of hidden fields can push the oldest entries out of an
  item's history, and the backup still has them.

## Templates

[Templates](reference/ui.md#templates) describes the Types page and the
template editor, and [the template tutorial](tutorial/template.md) walks
through them.

- A template has a name and an item type, an optional description and a list
  of coordinates. A custom field coordinate also carries its field type (0 text,
  1 hidden or 2 boolean). A coordinate can be a field name pattern (`"kind":
  "fieldPattern"`) as below.
- A text coordinate can carry a `"datatype": ID` (see Datatypes). A template
  without datatypes is made, stored and scored as if datatypes did not exist.
- Any coordinate (`name` too) can carry `"optional": true`. The key is left
  out when false, just as `datatype` is left out when there is none. So a
  coordinate without the key is required.
- Templates are stored in the tool note as its `templates` section (see The
  tool note).

  ```json
  {"version": 1, "templates": [
    {"name": "Computer", "type": 2, "coordinates": [
      {"kind": "field", "name": "user", "fieldType": 0},
      {"kind": "field", "name": "user password", "fieldType": 1}
    ]}
  ]}
  ```

- The allowed coordinates are `name` and `notes` and the built-in leaves of
  the template's type. Custom fields and field name patterns are allowed too.
  Names are unique ignoring case and surrounding spaces. A coordinate appears
  once per template, and a pattern once by its text ignoring case.
- The description is free text of at most 500 characters. Otherwise the
  answer is 422 "A description holds at most 500 characters". It is stored as
  `"description": "..."` and left out when empty. `GET /api/templates` and
  MCP's `list_templates` answer it when it is set.
- Matching ignores the description, like the description of a datatype. So
  do the fill score, the order of several matches and the duplicate warning.
- Items carry no marker, so membership is duck typed. An item matches a
  template when it has the template's type and a non-empty value for every
  required coordinate. A required pattern needs that value in at least one
  field that fits it.

### Fill score

The fill score is computed per item and template to find near misses. The
item type counts as one more thing to match.

- `total` is the template's required coordinates plus 1. `filled` is the
  required coordinates the item has filled, plus 1 when its type matches
  (`typeMatches`). The score is filled/total.
- A full match has `filled` equal to `total`, so it still needs the type.
  `missing` lists the template's required coordinates that the item has no
  value for as grid column ids. It is empty for a full match. Column names are
  not secret, so MCP carries them too.
- Every required coordinate with a datatype adds a format term. It adds 1 to
  `total` and its format score to `filled`. The format score is the value's
  score or the lowest one over the URIs for `login.uris`.
- The format score is 0 for a missing value and for one longer than the value
  limit. A boolean field in the item scores 0 too.
- An optional coordinate with a datatype adds its term only when the item has
  a value for it. Each term is floored to two decimals, so a partial value
  never counts as a whole point.
- A full match still needs `filled` equal to `total`. So a value off its
  format makes the item a near miss, with the value not in `missing`. An
  unknown or broken datatype counts as no datatype.
- Among several full matches the one with the most required coordinates wins.
  After that comes the one with the most format terms and then the one with
  the most optional coordinates that the item has filled. The first listed
  wins the last tie.
- A near miss has at least 2 matched and is not a full match. The grid's
  `template` column shows the match or else the best near miss. The highest
  score wins, and on a tie a matching type comes first.

### Duplicates and optional coordinates

- Two templates with the same item type score alike for every item when their
  coordinates are the same as a set. Each coordinate then counts by its column
  and its datatype and by whether it is optional. So the one listed first
  takes every full match and the other never gets an item. The order of
  the coordinates and the field types do not change a score and are ignored.
- A pattern compares by its text ignoring case. So two templates that are
  alike but for the pattern are no duplicates. Nor is a pattern the same as a
  field coordinate of that very name.
- A duplicate is a warning and not a refusal. Each template that duplicates
  one listed before it gets one warning that names the first template of its
  kind. It reads `LATER: same type and fields as EARLIER, which is listed
  first and takes every match.` The `warnings` of `GET /api/templates` carry
  them. The editor shows the same warning for its draft before saving.
- Optional coordinates are for items that have a field only sometimes. An
  optional coordinate is not needed for a full match. Its presence adds
  nothing to `total` or `filled`, and it is never in `missing`. With a
  datatype and a value in the item it adds its format term like a required
  one.
- A template needs at least one required coordinate (422 "a template needs at
  least one required field"). So an item whose type alone matches never
  matches a template of only optional coordinates. A template with no
  coordinates at all is matched by its type alone. Fields outside the template
  stay ignored.
- For MCP a secret column's format term is its presence term, which is 1 when
  set and 0 when not. It has no `formats` entry either. So MCP learns nothing
  about a secret beyond its presence, and a pattern can never be an oracle on
  one.
- What counts as secret goes by the field's type in the item. When the item
  has no such field it goes by the template's `fieldType`, and for a pattern
  by each field's type in the item. So MCP can call an item a full match that
  the UI calls a near miss.
- The UI shows a hint for template design. The most copied values belong in
  the built-in login slots (`login.username`, `login.password` and
  `login.totp`). The browser extension copies those straight from the item
  list. Custom fields need the item opened, and autofill matches them by name
  against a form input's name or id.

### Field name patterns

A template coordinate can match custom fields by a name pattern. So a template
can say that fields named like `user_*` exist and fit a datatype. A pattern is
stored as its own kind as `{"kind": "fieldPattern", "pattern": "user_*",
"fieldType": 0}`, with `datatype` and `optional` as on any coordinate. A `*`
in the name of an ordinary field coordinate stays a literal character.

- The syntax is a glob where `*` matches any run of characters (also none)
  and everything else is literal. It is matched against the whole field name
  ignoring case and surrounding spaces. A pattern needs at least one `*` and
  some other character (422 "a pattern needs a * and some other character").
- A pattern's field type is text or hidden and never boolean, since a boolean
  has no format to check. Two patterns of one template whose text is the same
  ignoring case and surrounding spaces are refused like a coordinate listed
  twice. A pattern and a field coordinate of the very name `user_*` are two
  coordinates.
- A pattern looks at the item's custom fields that have a value. It leaves out
  those that an exact field coordinate of the template names, since they
  belong to that coordinate. A field that two patterns fit counts for the
  first one listed only.
- A required pattern needs at least one such field, while an optional one is
  satisfied by none. It counts as one coordinate in `total` and `filled`
  however many fields fit it. `missing` names it as `fields.user_*`.
- Every field that the pattern has is scored against the datatype. The
  pattern's format term is the lowest of them. Its `formats` entry is the
  field that scored lowest, under that field's own column (`fields.user_b`).
- A required pattern without a field adds a term of 0 under `fields.user_*`.
  An optional one without a field adds no term. The kept format results and
  the Statistics rows go by the real field's column.
- What counts as secret goes by each real field's type in the item. The
  pattern's `fieldType` is used only when New item creates a field for it,
  under the name the user types (one field per pattern).
- Fields outside the template stay ignored. So a pattern says that fields
  named like it exist and fit. It does not say that every custom field of the
  item follows it.

### Routes and `applyTemplate`

- `GET /api/templates` answers `{"templates": [...], "revisionDate": ...,
  "toolNoteId": ..., "toolNoteName": ..., "saving": bool}`. The
  `revisionDate`, the id and the current name are the tool note's. `GET
  /api/grid` carries `toolNoteId` too, so the grid knows the note's row by id
  and never by name.
- Notes that hold no valid templates read as an empty list plus `error` and
  match nothing. `warnings` is there only when there are any. It names each
  coordinate whose datatype is unknown or broken (a pattern as `the pattern
  fields.user_*`) and each duplicate.
- While a save is pending or committing the route answers the templates as
  those saves leave the stored ones, with `"saving": true`.
- `PUT /api/templates` with `{"changes": [...]}` changes single templates by
  name (see `setToolNoteSection` in Writes). It validates the changes on the
  templates as the saves under way leave them. An invalid template gets 422,
  and so do a name taken and one that no template has. Nothing is queued
  then.
- Otherwise the route queues a `setToolNoteSection` of `templates` with the
  summary `Save the templates`. It is a `ui` entry that is allowed to touch
  the note. The route starts a commit at once in the background and answers
  202 `{"entryId": N, "templates": [...]}`.
- A whole list (`{"templates": [...]}`) is a 422 that says the templates are
  saved as changes. A `revisionDate` in the body is accepted and ignored.
- The Types page sends an `addTemplate` for a new template and a
  `removeTemplate` for a delete. For an edit it sends a `setTemplate`, after a
  `renameTemplate` when the name changed. `moveTemplate` exists in the API
  only.
- `GET /api/template-matches` answers per item id with the tool note left
  out. Each answer is `{"match": name or null, "scores": [{"template",
  "score", "typeMatches", "filled", "total", "missing"}]}` with one score per
  template in list order.
- A score with format terms also has `formats` with one entry per coordinate
  that has a datatype. The entry is `{"column", "datatype" (its name),
  "score", "distance", "firstEdit", "expected", "tooLong"}`. The UI gets
  secret columns too with `firstEdit` and `expected`, but never a character of
  the value.
- `GET /api/grid` carries the vault's custom fields as `fields` (`name` and
  `fieldType`) for the editor's pick. That is every field name that some item
  has, also with an empty value. The tool note and linked fields are left out.
  Where items disagree hidden wins (the secret rule), and otherwise the most
  common type does.
- The operation `applyTemplate` takes `itemId`, `revisionDate` and
  `template` by name along with a `mapping` `{template column: source
  column}`. Every target must be a coordinate of the template.
    - With the same type the mapped values move and unmapped leaves stay. A
      custom field source is removed, a built-in source is cleared and `name`
      stays.
    - With another type it is a `convertItem` with the same mapping.
- Either way every template field that the item lacks is created empty with
  the template's field type. An optional one is created too, so the item shows
  the slot. A new target field gets the template's field type.
- A field name pattern creates no field, as there is no name to give it. It is
  no target of the mapping either. The secret rule applies, but a text value
  into a hidden template field is allowed.
- Committed from the queue the operation puts the template's required secret
  columns that the item has empty afterwards on the to-fill list. A required
  hidden pattern adds nothing there.
- Convert to template maps the item's leaves onto the template's coordinates.
  It leaves unmapped leaves as they are. A secret into a non-secret coordinate
  and one value in two coordinates are refused in the dialog. A coordinate
  mapped onto itself is left out of the mapping.
- The type guidance under the editor's type select is in
  `frontend/src/templates/typeGuidance.ts`. So the user picks types the same
  way every time.

## Datatypes

A datatype is a named pattern that the user creates, and no presets ship. It
is defined once and used by template coordinates.
[Datatypes](reference/ui.md#datatypes) describes the Datatypes tab and its
editor.

- A datatype is for a value of the right shape. It says how well a value
  matches its format but never that a value is right. A pattern checks shape
  rather than meaning, so the wording is always "matches format" and never
  "valid".
- bwtidy never writes anything about datatypes into items. Removing a datatype
  leaves every item as it was.
- A datatype applies to text coordinates. These are `name` and `notes` and the
  text built-in slots of the template's type. `login.uris` counts as well,
  where each URI is scored and the lowest counts. Custom fields of type text
  or hidden count too.
- A datatype never applies to a boolean field or a number. A template that
  puts a datatype on those is a 422 that names the coordinate.
- Datatypes are stored in the tool note as its `datatypes` section, which is a
  list. The parser is in `sections/datatypes.py`. An entry looks like this.

  ```json
  {"id": "1f0c9a3e", "name": "PIN", "pattern": "\\d{4,8}",
   "description": "", "ignoreCase": false,
   "examples": ["1234"], "counterExamples": ["12"]}
  ```

- `id` is 8 random hex characters made by bwtidy. Names are unique after case
  folding and trimming. Examples must score 1 and counter-examples below 1,
  with at most 50 of each.
- The checks run when the section is queued or written and when it is
  loaded, as the note is untrusted too. A datatype that fails on load is
  kept and marked broken. It scores nothing and counts as no datatype.
- A broken datatype goes only by being fixed or removed, since a save with one
  in it is refused. A section that is no list reads as none with the problem
  in `error`.
- `"wholeValue": false` is stored only for a datatype whose pattern may match
  part of a value. Without the key the pattern matches the whole value.
  Another value than true or false is refused, and `wholeValue: true` is
  never written.
- A template coordinate names a datatype by `"datatype": ID`. An unknown id
  counts as no datatype, and `GET /api/templates` names it in `warnings`. So a
  template survives a datatype that went away by another way than the API.

### Scoring

- Matching runs on our own automaton engine (`patterns.py`) and never on a
  backtracking regex engine. The score is an edit distance. d is the least
  number of inserted, deleted or substituted characters that turn the value
  into a full match. The score is `1 - d / max(len(value), shortest match
  length, 1)`.
- A full match scores exactly 1. A score in an answer is floored to two
  decimals. For example the value `12a4` against `\d{4}` needs one
  substitution, so d is 1 and the score is `1 - 1/4 = 0.75`.
- With `wholeValue` false the characters before and after the matched part
  are free. Then d is the least number of edits that turn some part of the
  value into a full match. len(value) in the score is the length of that part,
  so `\d{4}` matches `id 1234` fully.
- A `^` first in the pattern takes away the free characters before. An
  unescaped `$` last takes away those after. With `wholeValue` true both
  anchors are allowed and change nothing, and anywhere else they are a pattern
  error. The free characters cost no automaton states, so the limits and the
  bound on the work stay as they are.
- The editor has typing rules for the anchors. A `^` first and an unescaped
  `$` last tick Whole value and are taken out of the typed text. While the box
  is ticked either one alone goes too, as it is redundant. With the box
  unticked one alone stays and anchors only that side.
- `firstEdit` is a position in the value and `expected` holds text from the
  pattern only. So neither shows a character of the value.
- Results are computed after every load of the vault in RAM. That is also how
  a change of the datatypes or the templates arrives. The results are kept in
  memory only (`Formats.results`) by item id and column along with the
  datatype's pattern and flags.
- They are never keyed by a hash of a value and never logged. The next load
  drops them, and so does a logout.
- MCP lists only the datatypes that a non-secret column uses. It sees format
  results for non-secret columns only (see
  [What an agent can do](explanation/mcp.md)). No MCP tool
  proposes a datatype or a corrected value. The editor warns that an agent can
  read the pattern and the examples, so they must be made-up values.
- In the grid a cell's datatype is the datatype of its column in the template
  that the row's `template` column shows. That is the row's match or its best
  near miss. A cell with a queued value has no format mark, as the result is
  about the vault's value.
- A secret column shows the numbers and positions only. A value off its format
  saves like any other. The text under an editor is a warning and never blocks
  (only New item blocks, see Grid). The value being typed is in no query
  cache.

### The routes

- `GET /api/datatypes` answers `{"datatypes": [...], "saving": bool}` and
  `error` when the section cannot be read. While a save is under way it lists
  what that save holds. Each datatype has these keys:
    - the stored keys
    - `wholeValue` always, as true or false
    - the pattern facts `states`, `maxRepeat` and `shortest` (null when
      broken)
    - `broken` with the reason or null
- `PUT /api/datatypes` with `{"changes": [...]}` changes single datatypes by
  id (see `setToolNoteSection` in Writes). It validates the changes on the
  datatypes as the saves under way leave them. A failure is a 422 and nothing
  is queued.
- Otherwise the route queues a `setToolNoteSection` of `datatypes` with the
  summary `Save the datatypes`. It starts a commit at once and answers 202
  `{"entryId": N, "datatypes": [...]}`.
- A new datatype comes without an `id` and gets one here, and an id in an
  `addDatatype` is a 422. Unknown keys such as the facts of a GET are left
  out.
- Deleting a datatype that a template uses is a 422 that names the templates.
  That holds for a template that is stored or in a save under way. The write
  checks it again on the note as it is then. A whole list (`{"datatypes":
  [...]}`) is a 422 that says the datatypes are saved as changes.
- `POST /api/datatypes/check` is for the editor's live preview. It takes
  `{"pattern", "ignoreCase", "wholeValue", "examples", "counterExamples",
  "samples"}`. `wholeValue` is true when left out. Each list holds at most 50
  values, or the answer is a 422.
- The check answers the facts and a result for every example, counter-example
  and sample. For a pattern that the engine does not take it answers
  `{"error": {"message", "column"}}`.
- A result is `{"distance", "score", "firstEdit", "expected", "repeatsUsed",
  "steps", "tooLong"}`. Too long gives score 0 and `tooLong` true with null
  for the rest.
- `POST /api/datatypes/{id}/check` with `{"value"}` is for the grid's live
  editing. It answers the result of one value against a stored datatype. An
  unknown id gets 404 and a broken one 422.
- What these two routes take can be a secret being typed. It is never stored
  or logged, and a refused body is never echoed. So they read the body
  themselves rather than through FastAPI's validation. The frontend keeps
  what is checked in the dialog's state and out of the query cache.

## Statistics

The Statistics page ([Statistics](reference/ui.md#statistics)) opens from the
Datatypes tab and not from More actions. It is a tool for tuning patterns. A
normal user only needs it once a complicated pattern hits a limit of the
engine (`patterns.py`).

- `statistics.py` keeps one collector per worker process on the vault cache.
  For every item, column and datatype that the scoring reached it keeps the
  last scoring. That is these facts:
    - the item name and the column
    - the datatype's name and its pattern facts (`states`, `maxRepeat` and
      `shortest`)
    - the length of the value after NFC
    - the distance
    - the most copies used per counted repetition
    - the steps and the time it took
    - whether it was too long
- A column with several values (`login.uris`) has one row. It holds the
  longest length, the distance that counts and the most copies. The steps
  and the time are summed. A column without a value has no row.
- Each datatype has counters since the login. They count the values scored
  and the values too long, where each URI counts as one value. They also keep
  the slowest value's time and the total time of the last reload.
- The counters start over when the datatype gets another pattern, and they go
  when it goes. A broken datatype scores nothing and is not listed.
- The statistics live in memory only. Every load of the vault scores all
  values again, so it replaces the rows. A logout empties it all.
- A worker exits with its session, so the numbers are per account and start
  empty with each login. Nothing of them is logged or reaches SQLite.
- The statistics never hold a value or a character of one, only lengths and
  counts. The checks behind the live previews do not count, as they score no
  item.
- MCP cannot reach the statistics. No tool reads them and no answer carries any
  of them. The length of a secret is known to this page only, which needs the
  session.
- `GET /api/statistics` answers `{"limits", "reloads", "datatypes", "rows",
  "rowCount"}`. These are the limits from `patterns.py` and the number of
  reloads in this session. Each datatype comes with its facts and counters.
  The rows are the slowest 500 first, and `rowCount` is the number kept.
