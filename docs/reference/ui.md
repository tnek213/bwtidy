# The web UI

This page describes every page, menu and button of bwtidy. It follows the
app bar from Vault through Types and Queue to the Change log. The pages that
open from elsewhere come next and the app bar itself comes last.
[Keyboard](#keyboard) at the end lists the keys.

The pictures show bwtidy's test vault as the app looks now. The docs tests
take them (see the developer guide `dev/testing.md` in the repository). A
magenta outline marks what to look at or click. A number in its corner gives
the order of the clicks.

Every edit you make waits in the queue as an unsaved change until it is
written. [How edits are saved](../explanation/edits.md) explains the queue
and the write.

## Vault

The Vault page is a grid with one row per item. The grid shows the items that
are not archived, and the trash is left out as before. Archived items stay in
the backups. Each column is a coordinate, which is a place a value can be such
as `login.username` or `fields.PIN`. The columns sit under the groups Item and
Custom fields and under a group for each item type that has fields of its own.
`name` and `template` stay pinned on the left under the Item group. The other
item columns sit under the Item fields group.
A header's tooltip gives the full coordinate and how many items have a value
in it.

A column shows for every coordinate that some item has a value in.
`favorite` and `reprompt` are always there, so you can set them on any item.
A false value counts as empty and a masked secret counts as a value. That
holds for the count in a header's tooltip and for Hide empty columns. The
count is over the whole vault and not over the shown rows.

`type` cannot be edited in a cell. [Convert to template…](#cell-menu) is the
way to give an item another type.

### Columns

The built-in values have these columns.

| Group | Columns |
| --- | --- |
| Item | `name` `template` |
| Item fields | `type` `folder` `organization` `collections` `notes` `favorite` `reprompt` `attachments` `passkeys` `revisionDate` |
| Login | `login.username` `login.password` `login.totp` `login.uris` |
| Card | `card.cardholderName` `card.brand` `card.number` `card.expMonth` `card.expYear` `card.code` |
| Identity | `identity.` followed by `title` `firstName` `middleName` `lastName` `address1` `address2` `address3` `city` `state` `postalCode` `country` `company` `email` `phone` `ssn` `username` `passportNumber` or `licenseNumber` |
| SSH key | `sshKey.privateKey` `sshKey.publicKey` `sshKey.keyFingerprint` |

- A custom field is `fields.NAME` with its name exactly as it is, spaces and
  dots included. When an item has two fields of the same name the second is
  `fields.NAME#2`. A name that itself ends in `#` and a number always shows
  its count, as in `fields.key#2#1`.
- `folder` holds the folder's name. `organization` holds the organization's
  name and is empty for a personal item. `collections` holds a list of
  collection names.
- `login.uris` holds the list of URIs. Each URI keeps its match setting,
  which the grid and the search leave out. MCP and the [Queue](#queue) show
  it by its word (`domain` `host` `startsWith` `exact` `regex` or `never`).
  A URI without one follows the default of the browser extension,
  which is not in the vault.
- `attachments`, `passkeys` and `revisionDate` are read-only. `attachments`
  holds the file names in the item's order and `passkeys` the number of
  passkeys. A merge does not move them.
- An item's id, its dates of creation and deletion and its password history
  have no column. Neither do the passkeys themselves or what an attachment
  holds besides its file name. Every write keeps them as they are.

### Toolbar

![The toolbar above the grid with its buttons and filters and the number of items](../images/reference-toolbar.png)

- New item opens the New item dialog (see [New item](#new-item)).
- To fill in (N) shows only the items with a secret field on your To fill in
  list. That list holds the empty secret fields you still have to fill in
  (see [The bwtidy note](../explanation/tool-note.md#what-it-holds)). The
  chip is there while the list is not empty. A second click shows every row
  again.
- Own generator settings (N) shows only the items with a generator setting of
  their own. The chip is there while at least one item has one.
- Search keeps the rows where every word is in some text cell, though never
  in a secret one. It tints the cells that hold a word. Search and the
  filters look at the saved values and not at the queued ones.
- The Type and Folder filters keep the rows with the value you pick, and so
  do Organization and Collection. No folder and No collection keep the items
  without a folder or a collection. Personal keeps the items in your personal
  vault.
- Template keeps the items that match a [template](#templates). It can also
  keep the near misses of a template (Near misses of NAME) or the items that
  match none (No template).
- Format set to Off their format keeps the rows with a value that does not
  fully match its [datatype](#datatypes). An empty value counts too. Partial
  keeps the rows with a value that matches in part.
- Hide empty columns hides the columns with no value in the shown rows.
- Hide rare field columns hides the columns that Rare fields has taken in (see
  [Cells](#cells)). It is off while Rare fields is off and turns on by itself
  once N is above 0.
- Show queued changes shows the changes waiting in the queue as if they were
  written. It is on by default. When several entries change one cell the
  newest one shows. A queued secret stays masked without an eye, as the vault
  does not hold it yet. A field that only a queued change adds gets a column
  of its own.
- Columns opens the column chooser (see
  [Show or hide columns](../how-to/show-hide-columns.md)). Its Merge selected
  columns opens Merge columns for the two or more columns you selected for
  merge. There you pick the Target column. Clear deselects them.
- N items (or N of M items) says how many rows the filters keep.

### Cells

![Four cells of a login with the password masked and its eye outlined](../images/reference-cells.png)

- A double click, Enter or typing edits the cell. A text cell changes in
  place. `login.uris` and `collections` open a list dialog. `folder` offers a
  pick of the folders or a new one and `organization` opens a dialog. A secret
  opens a dialog that never shows the current value, and Show what I type
  shows what you type. A secret input skips spell check and autocorrect.
- For the `organization` of a personal item you pick the organization and at
  least one of its collections. The dialogs offer every organization and
  collection of your vault, also those that hold no item yet. An organization
  without collections shows disabled because it cannot take an item. Create
  a collection in another vault app first.
- For the `organization` of an organization item the only choice is Personal
  vault. bwtidy then makes a personal copy and moves the item to the trash.
  Its attachments are copied. Its passkeys and password history stay with
  the old item in the trash. Everyone who shares its collections loses the
  item.
- A text or boolean field can sit in a column that is secret on other items.
  It keeps its type, so its dialog says that the value is stored as plain
  text that an agent can read. A boolean field gets a True checkbox and a
  linked field has no value of its own.
- Right click, the context menu key or Shift+F10 opens the
  [cell menu](#cell-menu).
- The eye of a secret cell has Reveal and Hide. Reveal shows the value for 30
  seconds or until the row scrolls away. Hide hides it at once. See
  [Secret values and backups](../explanation/secrets.md).
- The checkbox at the start of a row ticks the item for the
  [selection bar](#selection-bar). Shift-click ticks a range and the header's
  checkbox ticks every shown row.
- `template` shows the matching template. Without a match it shows the best
  near miss with how much of it is filled (`Computer 3/4`). An item is a
  near miss once two things fit, and its type counts as one. Hover a near miss
  for what it lacks. Sorting the column puts the items without a template
  first. The near misses follow from the least filled and the matches come
  last.
- `name` shows the type as a small icon after the name while `type` is
  hidden or scrolled out of view. In the same way it shows the template or
  near miss by its name while `template` is out of view.
- Rare fields (the last column) sits under the group Rare and shows for each
  item the fields that at most N items use. They show as JSON in one cell
  (`{ "sudo": "", "vlan": "20" }`) with a secret value behind an eye. Set N in
  its header menu, where 0 (the default) turns it off. N is kept for the
  account. Custom fields can go in and so can the fields under the item type
  groups. The columns of the Item group never go in. They are counted over
  the whole vault without the bwtidy note, so a search or filter never
  changes which ones go in. An item uses a custom field when it has the field,
  also with an empty value. It uses a field of its type only when that field
  holds a value. The cell shows
  the saved values and not the queued ones, and it cannot be edited.
- A double click on a column header's right edge fits the column to its
  content. The column grows to about 50 characters at most.

A cell's look tells you more:

- An amber background means a change waits in the queue. Its tooltip names
  the entry and says when the auto-commit writes your own edits. A cell with
  an agent's proposal cannot be edited until you approve or reject it. A cell
  with your own unsaved edit stays editable and starts from the queued value.
  A later edit of that cell is checked against bwtidy's own write of the
  earlier one, so it is no conflict.
- Faded and struck through means the row is queued for the trash.
- Light purple means the item changed elsewhere since you edited it. Nothing
  of that edit is queued. The cells whose shown value changed are a little
  stronger. A masked cell and `revisionDate` never get that mark. The marks
  stay until your next edit.
- Faint grey means the cell cannot hold a value (a login field on a card, say).
  The tooltip says why.
- An orange outline means the cell is on your To fill in list. A double click
  fills it in.
- A small round mark at the top right shows how well the value matches its
  datatype. It is filled for a full match and half filled for a partial one.
  It stays empty when the value does not match at all. The datatype is the
  one of the column in the template that `template` shows. A cell with a
  queued value has no mark, as the mark is about the saved value.
- A tiny tune icon at the bottom left means the item has its own generator
  setting.
- A corner in the warning color at the top left marks a text field in a
  column that is secret on other items. An agent can read it through MCP.

### Cell menu

Right click a cell to open its menu. The Cell part acts on the cell and the
Row part on the item. Only the entries that fit the cell show. The row of the
bwtidy note cannot be edited or ticked, and every entry of its menu is
disabled.

![The cell menu of a login's password cell, with Cell and Row parts](../images/reference-cell-menu.png)

- Reveal value and Hide value do what the eye of a secret cell does. On a
  Rare fields cell they name the secret they show. They are the way to reveal
  a value without a mouse.
- Edit value edits the cell like a double click.
- Remove value removes the value from the item.
- Mark to fill in puts an empty secret cell on your To fill in list. Unmark
  takes a cell off it.
- Generate new value replaces a password or hidden field with a generated
  value after a question. It shows on the `login.password` of a login and on
  a hidden custom field, never on a text or boolean field. The old value
  stays in the item's password history. It uses the item's own generator
  settings or else the default. An empty cell of a hidden column gets a new
  hidden field.
- Generator settings for this item sets the options of the password generator
  for this item alone. This helps with an app that cannot take long
  passwords. Use the default turns them off again. It shows on the same cells
  as Generate new value.
- Rename attachments shows on an attachments cell (see
  [Rename an attachment](../how-to/rename-attachment.md)).
- Add field adds a custom field with a name and a value to the item. You
  pick Text or Hidden as its field type. When the item already has an empty
  field of that name, that field keeps its type. A Hidden value for a field
  that is text on the item is refused, so the value never shows in the open.
- Convert to template… maps the item's values onto the coordinates of a
  template you pick. For another item type bwtidy creates a new item and moves
  the old one to the trash. A mapped custom field moves to its target and
  mapped notes are emptied. The other custom fields come along as they are. A
  field of the old type that you leave unmapped becomes a custom field named
  after it, hidden when it was secret. So `login.password` becomes the hidden
  field `password` and the URIs become one text field with one per line.
- Merge into item… moves values of this item into another one. Each value goes
  into a column you pick or stays with Don't move. Then this item moves to the
  trash. A list going into a list offers Add to the list or Replace. Add to
  the list keeps the target's URIs first and adds those it lacks, each with
  its own match setting. An agent's merge always replaces. A new field keeps
  the type of its source, so a hidden value stays hidden. See
  [Find and merge duplicates](../how-to/merge-duplicates.md).
- Move to trash moves the item to the trash after a question.

### Header menu

The three dots in a column header open its menu, and so do the context menu
key and Shift+F10 on the header. This is the menu of a field column.

![The header menu of the custom field column Password](../images/reference-header-menu.png)

- Rename field… renames the custom field in every item that has it. Each
  field keeps its type and its place in the item. A name that another field
  of the item already has makes it a merge.
- Merge into… merges the column into a target column you pick. A built-in
  field such as `login.username` can be the target for items whose type has
  it. For another type that is a conversion, so use Convert to template…
  instead.
- Merge near duplicates… merges the column with the columns whose names
  differ only in case or spaces. It is there when such columns exist. A
  colored dot in their headers marks them, and the dot's Merge these does the
  same.
- Select for merge selects the column for Merge selected columns in the
  column chooser. Deselect for merge takes it out.
- Set N in the Rare fields column sets N from 0 to 99 (see Rare fields in
  [Cells](#cells)).
- Manage folders… in the Folder column lists every folder with its number of
  items. Rename gives a folder a new name in place. Save stays off for the
  name of another folder, also when only its case differs (Straße and STRASSE
  count as one name). Delete deletes an empty folder, and a folder that holds
  items cannot be deleted even when they are in the trash or the archive. A
  folder with a rename or delete in the queue takes no other until it is
  written. An empty name is refused. So is a name equal to a secret value of
  any item in the folder (the trash and the archive count too). A rename or
  delete fails as a conflict when the folder got another name elsewhere or is
  gone. Retry then works on the name the folder has.

A merge that finds items with a value in more than one of the columns asks
which value each of them keeps (Choose the values to keep). The values not
kept are removed. A field that moves into a field the item lacks is renamed
in place, so it keeps its type and its place. No merge moves a secret value
into a column that is not secret.

Your vault adds `NAME: VALUE` to an item's password history for every hidden
field that an edit renames, changes or removes. It keeps the newest 5
entries. A rename or merge of hidden fields can therefore push the oldest
entries out of the history, and the backup still has them.

### Selection bar

The selection bar shows below the grid while any row is ticked.

![The selection bar with 2 selected, Move to trash and Clear](../images/reference-selection-bar.png)

- N selected says how many items are ticked.
- Move to trash moves them all to the trash in one write. One question that
  lists them comes first.
- Clear unticks every row. A search or filter that changes the shown rows
  unticks them too.

### New item

New item adds an item of any type or from a stored template (Start from). The
dialog asks for the Name and Folder and the fields. It also asks for the
Organization when you belong to one.

![The New item dialog started from Login with the login's fields and Generate a password](../images/reference-new-item.png)

- You type the secret fields in the dialog, where they stay hidden until you
  tick Show what I type. An item started from a type may leave a secret field
  empty, and that field goes on your To fill in list.
- Generate a password shows for a login and is on by default. The password
  is generated and nobody sees it until you reveal it in the grid.
- From a template every required field needs a value that fits its
  datatype's format, or Create stays disabled. A field marked optional may stay
  blank. For a field name pattern (like `user_*`) you name the field too. Only
  this dialog asks for it. A grid edit or an agent's proposal may leave a
  template's field blank or off its format. A datatype that is broken or gone
  blocks nothing.
- An SSH key needs only its private key in OpenSSH or PEM format without a
  passphrase. bwtidy fills in its public key and fingerprint. The same
  happens whenever bwtidy writes an SSH key item with one of the two empty,
  as after Convert to template. A value already there is kept. bwtidy reads
  Ed25519 and RSA keys as well as ECDSA keys on P-256, P-384 and P-521. A key
  with a passphrase or one bwtidy cannot read fails the write, and nothing of
  the item is written.
- A Folder that does not exist yet is created with the item.
- A personal secure note named bwtidy is refused, since bwtidy would take it
  for its own note.
- Create queues the new item. It shows in the grid once it is written.

### Alerts

- bwtidy's note is named "NAME" now shows when the bwtidy note has another
  name than the one it should have, for example after a rename in another
  app. Rename it back gives it that name again. Keep this name keeps NAME and
  the warning goes away (see
  [The bwtidy note](../explanation/tool-note.md#renaming-the-note)).
- Your master password changed shows after a login with a changed master
  password while backups made before the change exist. Type the previous
  master password in its field and click Re-encrypt to re-encrypt the old
  backups it opens with the current one. The banner then says how many it
  re-encrypted and how many old backups are left. Later hides it until the
  next login. Continue without it stops the banner until your master
  password changes again. The backups stay and their yellow Restore still
  takes an earlier password. You can also restore them by hand with that
  password (see
  [Backups after a new password](../explanation/login.md#backups-after-a-new-password)).
- Backups need an earlier master password shows after the first login of
  this version when the master password that an earlier version kept in the
  bwtidy note did not open some backups. It names the files and keeps them.
  Type an earlier master password at their yellow Restore in the Change log
  or use it to restore them by hand (see [Restore a vault from a backup](../restore.md)).
- Your server may be too old shows after a login when your server is a
  Vaultwarden older than the version bwtidy is tested with, or when bwtidy
  cannot read its version. Changes still go through but may fail. Close it
  until the next login (see
  [bwtidy and the Bitwarden CLI](../explanation/bw-cli.md#which-version-of-the-cli)).

## Types

The Types page has two tabs, Templates and Datatypes. A save closes the
editor at once and the list shows a Saving chip until it is written. A
refused save opens the editor again with the reason.

Above the tabs a note says when the bwtidy note is archived and your account
has no premium. The next save then takes the note out of the archive (see
[The bwtidy note](../explanation/tool-note.md#how-bwtidy-writes-it)).

### Templates

A template says which fields an item of a kind should have. An item matches
it when it has the template's type and a value in every required coordinate.
Each value must also fit the coordinate's datatype.

- New template opens the template editor.
- The list has the columns Name, Description and Type. Coordinates shows one
  chip per coordinate with its datatype and `optional` or `pattern`. Matching
  items comes next and then Edit and Delete, where Delete asks first. A
  warning above the list names a template that duplicates an earlier one or a
  datatype that is unknown or broken.

![The Templates tab with the template Device admin, its two coordinates and its matching items](../images/reference-templates.png)

The template editor opens from New template and from Edit.

![The template editor of Device admin with its two coordinates](../images/reference-template-editor.png)

- Name, Type and Description describe the template. Under Type the editor says
  what the type is for and what it is not for. The description holds at most
  500 characters and plays no part in matching.
- Add coordinate adds a row. Its Coordinate picks a built-in slot of the type
  or a field of the vault. New field… picks one the vault does not have yet
  and Field name pattern… a pattern like `user_*` for several fields at once.
- A field or field name pattern also has a Field type of Text, Hidden or
  Boolean. A pattern is Text or Hidden. Every row but a Boolean one can take a
  Datatype. Optional means the coordinate is not needed for a match and ✕
  removes the row.
- A coordinate can be in a template once, and a pattern once by its text
  ignoring case. A template needs at least one coordinate that is not
  optional. A template with no coordinates at all is matched by its type
  alone.
- Save saves the template. A coordinate that no item has gets a light warning
  background.
- Save keeps the editor open with the reason for the name of another template,
  also when only its case or the spaces around it differ (Straße and STRASSE
  count as one name). A template can take its own name in another case.
- A New field name that equals a field of the vault apart from case and
  spaces is offered as that field instead.

The values you copy most belong in the built-in login slots `login.username`,
`login.password` and `login.totp`. The Bitwarden browser extension copies
those straight from its item list, while a custom field needs the item opened.

#### How items match

An item matches a template when it has the template's type and a value in
every required coordinate. Fields outside the template do not matter. bwtidy
writes nothing into an item to mark its template.

The fill score counts the type and each required coordinate as one point.
Each coordinate with a datatype adds one more point for its format, which
scores from 0 to 1 (see [Datatypes](#datatypes)). An optional coordinate adds
only its format point and only when the item has a value for it. A format
point is rounded down to two decimals, so a partial match never counts as a
whole point. A missing value and a boolean field score 0.

`Computer 3/4` in the `template` column is a near miss with 3 of 4 points.
An item matches when it has every point, so a value off its format makes it
a near miss too. A near miss has at least 2 points. The tooltip lists the
coordinates without a value and the values off their format.

When an item matches several templates the one with the most required
coordinates wins. Next come the most coordinates with a datatype and then the
most optional ones the item fills. The template listed first wins the last
tie. Without a match the column shows the near miss with the highest score,
and on a tie one of the item's type comes first.

Two templates of one type with the same coordinates would score every item
alike. The coordinate's datatype and whether it is optional count, while the
order and the field types do not. The first one would take every match. The
list warns about the later one, and so does the editor before you save it.

#### Field name patterns

A field name pattern such as `user_*` stands for the custom fields whose
names fit it. `*` stands for any run of characters and the rest is literal.
The pattern matches the whole name and ignores case and the spaces around
it. It needs a `*` and at least one other character.

The pattern looks at the item's custom fields that have a value. A field that
a field coordinate of the template names belongs to that coordinate. A field
that two patterns fit counts for the first one. A required pattern needs at
least one field and an optional one needs none. It counts as one coordinate
however many fields fit. Its format point is the lowest score of its fields.

A pattern says that fields named like it exist and fit its datatype. It does
not say that every custom field of the item follows it.

#### Convert to template

Convert to template… in the cell menu maps the item's values onto the
template's coordinates. Values you do not map stay where they are. A mapped
custom field is removed after its value moves and a mapped built-in field is
cleared, though `name` stays. The dialog refuses a secret going into a
coordinate that is not secret and one value going into two coordinates.

Every field of the template that the item lacks is created empty with the
template's field type, also an optional one. A pattern creates no field
since it has no name. A required secret field left empty goes on your To fill
in list. For another item type the conversion creates a new item and moves
the old one to the trash.

### Datatypes

A datatype is a named pattern that a template coordinate can use. It says how
well a value matches its format and never whether the value is right.

- New datatype opens the datatype editor.
- Pattern limits and statistics opens the [Statistics](#statistics) page.
- The list shows each datatype's Name, Pattern and Description and the
  Coordinates using it. A broken datatype says Broken with the reason next to
  its name. Each row has Edit and Delete, but a datatype that a template uses
  cannot be deleted.

The datatype editor opens from New datatype and from Edit.

![The datatype editor of User name with its pattern and examples and a value to try](../images/reference-datatype-editor.png)

- Name and Description say what the datatype is called and what it is for.
- Regular expression holds the pattern. The help icon after "Supports" lists
  the syntax it takes.
- Whole value means the pattern must match the whole value instead of any
  part of it. Ignore case ignores letter case. A `^` typed first and a `$`
  typed last tick Whole value and leave the pattern. While Whole value is
  ticked a single `^` or `$` at its end leaves the pattern too. With the box
  unticked a single one stays and anchors that end only.
- Under the pattern the editor shows its number of states and its largest
  repeat and its shortest match. A broken pattern shows the error at its
  column instead.
- Examples and Counter-examples take at most 50 values each, one per line.
  The examples must match fully and the counter-examples must not. A tick or
  a cross marks each line and turns red when the line is wrong. Hover it to
  see how far the line is from a match. Make the values up because an agent
  can read them.
- Try takes values to check and never saves them.
- Save is on once the name is free and the pattern and the examples are
  right. Names are compared ignoring case and the spaces around them.

#### How a value is scored

A datatype checks the shape of a value and never its meaning, so the UI says
"matches format" and never "valid". The score is 1 for a full match and
otherwise depends on the distance. That is the least number of characters to
insert, delete or replace to turn the value into a full match. The score is
`1 - distance / length`, where the length is the value's length or else the
pattern's shortest match when that is longer. It is rounded down to two
decimals. `12a4` against `\d{4}` needs one replacement and scores 0.75.

Without Whole value the characters before and after the matching part are
free, so `\d{4}` matches `id 1234` fully. The length is then that part's. A
value longer than the limit on the [Statistics](#statistics) page scores 0.
For `login.uris` the lowest score of its URIs counts.

A datatype fits `name`, `notes` and the text fields of the template's type,
`login.uris` and custom fields of type Text or Hidden. A boolean field and a
number take none. The hint under an editor shows the first position that
differs and what the pattern expects there, never a character of a secret
value. The hint is a warning only. A value off its format saves like any
other, apart from in [New item](#new-item).

A datatype that fails its checks when bwtidy loads it is broken. It scores
nothing and counts as no datatype until you fix or delete it. A coordinate
that names a deleted datatype counts as having none. bwtidy writes nothing
about datatypes into your items, so deleting one leaves every item as it was.

## Queue

The Queue page shows what waits to be written. Your edits wait for the
auto-commit and an agent's proposals wait for your decision (see
[How edits are saved](../explanation/edits.md)).

![The Queue page with an agent's pending proposal to rename an item, its checkbox and the Approve selected button outlined](../images/explanation-queue-proposal.png)

An entry sits on one of four tabs and leaves them only while a write runs.
Most entries start on Pending. In a window narrower than 600 pixels the tabs
stand in a column.

```graphviz alt="A new edit or proposal starts on Pending. A proposal that would put a secret value into a plain column goes straight to Rejected. A write takes entries from Pending and moves each to Applied or Failed. Entries that the write does not reach go back to Pending. Reject moves an entry to Rejected. Retry writes a failed entry again and Dismiss deletes it."
digraph {
  rankdir=TB
  nodesep=0.4
  ranksep=0.4
  fontname="sans-serif"
  node [fontname="sans-serif" fontsize=13 shape=box style="rounded,filled" fillcolor="#ffffff" color="#5c6bc0" margin="0.12,0.06"]
  edge [fontname="sans-serif" fontsize=12 color="#455a64"]
  new [label="New" shape=plaintext style=""]
  Pending [fillcolor="#e8eaf6"]
  Applied [fillcolor="#f1f8e9" color="#558b2f"]
  Failed [fillcolor="#fff3e0" color="#e65100"]
  writing [label="Writing" style="rounded,dashed"]
  gone [label="Deleted" shape=plaintext style=""]
  new -> Pending [label="edit or proposal"]
  new -> Rejected [label="secret value refused"]
  Pending -> writing [label="commit or approve"]
  Pending -> Rejected [label="Reject"]
  writing -> Applied [label="written"]
  writing -> Failed [label="not written"]
  writing -> Pending [label="put back"]
  Failed -> writing [label="Retry"]
  Failed -> gone [label="Dismiss"]
}
```

- Pending holds your edits until the next write and an agent's proposals
  until you decide.
- Applied holds the entries written to the vault.
- Rejected holds the entries you rejected. It also holds a proposal that
  bwtidy refused because it would put a secret value into a plain column.
  Nothing of a rejected entry is written.
- Failed holds the entries whose write failed or was cut off. The reason
  says why. After a cut-off the write may still have happened.

Each tab shows the number of its entries you have not seen. A tab that stays
open for 4 seconds counts its entries as seen in this browser.

An entry starts with its summary. Under it come its number and its source
(ui or mcp), then when it was made and its operation. A table lists each
changed cell with its Item and Column and its Before and After. Secret values
are masked.

The summary names the kind of change, the items and the columns but never a
value. The table of a pending entry compares with the vault as it is now and
says so when the entry no longer fits. A decided entry keeps the table it was
decided on. A move to the trash shows as the column trash going from false to
true. A new item has a row for each value it gets, and a generated password
shows as `(generated)`.

The Auto-commit box above the tabs sets when your edits are written. After
seconds and Or at changes set the two limits and Save keeps them. After
seconds takes 1 to 3600 and Or at changes takes 1 to 1000.

A yellow box above the tabs shows when a pending or failed entry holds a
secret value queued before your master password changed. Its button Earlier
master password opens a dialog that takes the master password you had then.
Open recovers those values and re-encrypts the old backups it opens. The
Queue then lets you approve or retry the entries. This works whether or not
old backups exist and also after Continue without it (see [Logging
in](../explanation/login.md#backups-after-a-new-password)).

On Pending:

- Tick single entries or use Select all.
- Approve selected writes the ticked entries in one batch with one backup.
  An entry that cannot be written goes to Failed and the rest go on without
  it.
- Reject selected rejects the ticked entries.
- Approve all writes every pending entry in the same way.

On Failed:

- Retry writes the entry again. Over a change made elsewhere it asks first
  (Write over the other change?) and Cancel leaves the entry as it is.
- Retry is missing on an entry whose commit was cut off, as its write may be
  done already. It is also missing on a merge that needs a choice
  per item and on an entry whose secret value is gone after a restart.
- Retry of an entry whose item or folder is gone says so and leaves the entry
  as it is.
- Dismiss deletes the entry and its marks in the grid.

A failed entry that you do not dismiss is deleted after 30 hours
(`BWTIDY_FAILED_KEEP_HOURS` in
[Configuration](configuration.md#set-in-env)).

## Change log

The Change log has a row for each change that a write tried and a row for
each backup, newest first. A change's row names the fields it changed and
its backup. That backup is the vault as it was right before the write.

![The Change log with the two written edits, their backup outlined and the backup's own row outlined below them](../images/tutorial-change-log.png)

- The filters narrow the rows by time with From and To and by Source and
  Operation. Field, Items and Result narrow them too. Clear filters empties
  them all. Items takes a part of an item's name and asks for more of it when
  over 100 items fit. The page shows the newest 200 rows that match. With a
  filter set it lists only the backups that a shown change names.
- Diff report lists every operation on every field of the shown rows for Copy
  as text. It never holds a value.
- The table shows Time and Source first. Operation follows (hover it for what
  it did) and then Items, Result and Backup. Source is UI or MCP, or Mixed
  for a write that held both. Operation shows a label and the kind beside it.
  The kind is the word the MCP tools use too.
- The name on a backup's own row downloads the encrypted file. Decrypt it with
  `age -d` and the master password (see
  [Which master password opens a backup](../restore.md#which-master-password-opens-a-backup)).
- Restore on a row puts its items back as that backup holds them. It shows on
  a change that was written and whose backup still exists, though never on a
  change of the bwtidy note. A dialog first says what happens to each item.
  On a folder's row Restore gives the folder its old name back or creates a
  deleted folder again. On an attachment rename's row it gives the attachment
  its old name. The restore is a write
  like any other with a backup first and a row of its own. That row says From
  backup NAME and links to the change it undid while that change is on the
  page.
- A yellow Restore marks a change whose backup is old: it does not open with
  your current master password. Its tooltip says it needs an earlier master
  password. Clicking it asks for one and re-encrypts every old backup that
  password opens, the most recent first. It then says how many it
  re-encrypted and how many old ones are left. When the change's backup
  opens now the restore dialog follows as usual. Otherwise the backup needs
  an even earlier master password and its Restore stays yellow. You can
  close the dialog and come back later or restore by hand with the earlier
  password (see [Restore a vault from a backup](../restore.md)).
- A change whose backup is gone (deleted or past the retention) shows the
  backup's name struck through and has no Restore. A screen reader reads the
  name with "(deleted)" after it.
- Changes next to each other that share one backup show it in full on the
  topmost row and fainter on the rows under it. Restore works on each.
- A small restore icon marks a change that a later restore undid. That is the
  first later restore that put back one of its items from the change's own
  backup or an older one. Its tooltip says when and which fields of which
  items.
- Delete on a backup row deletes that backup for good after a question. The
  newest backup cannot be deleted. Neither can one that a running write or a
  queue entry still needs, and the dialog says why.

### Restore

The Restore dialog of a change lists its items with what happens to each. That
depends on where the item is in the backup and where it is now:

| In the backup | Now | What Restore does |
| --- | --- | --- |
| active | active in the same organization or personal in both | put back as before |
| active | in the trash | take out of the trash and put back as before |
| active | gone | create anew (passkeys and password history are lost) |
| active in an organization | active and personal | move back into the organization and put back as before |
| active | active in another organization than in the backup | create anew in its old place and trash the current one (passkeys and password history are lost) |
| in the trash | active | move to the trash |
| in the trash | not active | leave as it is |
| not there, as the change created it | active | move to the trash |
| not there | not active | leave as it is |

An item that is put back keeps the attachments it has now. An item created
anew gets the attachments that the backup holds for it.

An archived item outside the trash counts as active in the backup and in
your vault. Restore uses the values from the backup and keeps the archive
status of a current item. An item it creates anew starts outside the archive.
When the item stays archived its text ends in "(it stays archived)". Without
premium Bitwarden would take it out of the archive. So Restore refuses to
put back an archived item until you take it out of the archive yourself.
Moving it to the trash or leaving it is never refused.

An item whose folder is gone goes into the first folder of the same name. A
new folder of that name is created when there is none. A collection that is
gone becomes the collection of the same name in the organization or is left
out. An item that would end up in no collection keeps the ones it has now.
One that has none fails.

On a folder's row Restore leaves a folder that has its old name already. It
also leaves a deleted folder when another folder has its name now. It is
refused when the backup holds no such folder. It is also refused when the
folder still exists and another folder has the old name now.

Restore is refused before anything is written in these cases:

- the bwtidy note is among the items (save its templates on the Types page
  instead)
- the backup is gone or does not open with your master password
- the backup is damaged or lacks the listing of archived items, as one made
  before bwtidy kept them does (see
  [Migrate a backup made before archived items were kept](../restore.md#migrate-a-backup-made-before-archived-items-were-kept))
- an item that was not active when you opened the dialog is active now
- an archived item is in another organization than in the backup
- the backup lacks an attachment of an item to create anew

## Settings

Settings opens from More actions. It has the three sections Display, Password
generator and Delete data. Display holds the first three settings below.

![The Display section of the Settings page with Date and time format, Layout and Hide bwtidy's own note](../images/reference-settings-display.png)

- Date and time format sets how every date and time shows, in the browser's
  time zone. The date fields of the filters follow it too. The choice is kept
  for the account and follows it to every browser. Until it has loaded the UI
  shows System. Each choice shows the current time in its format:
    - System (the browser's own format)
    - ISO 8601
    - Europe
    - Europe (dots)
    - USA
- Layout is Normal or Compact, which fits more in a small window. Compact
  tightens the spacing and the app bar but keeps the grid's row height. The
  layout is kept in this browser for every account.
- Hide bwtidy's own note leaves the note that keeps your templates and
  settings out of the Vault grid (see
  [The bwtidy note](../explanation/tool-note.md)). The number of items and
  Select all then leave it out too. It is off by default and kept for the
  account.
- Password generator picks Password or Passphrase with the options of
  Bitwarden's own generator. Example shows what it makes and Another example
  makes a new one. Save keeps the choice as the default. An item can have its
  own from the cell menu. Without a default of yours it is a password of 24
  characters with all four kinds. These are the limits:
    - a password of 5 to 128 characters with at least one of A-Z, a-z, 0-9
      and special
    - a minimum of 0 to 9 for numbers and for special characters, where the
      kinds you pick with their minimums must fit the length
    - a passphrase of 3 to 20 words with a separator of one character or none
- Delete my data deletes every backup (the newest one too), the Change log
  and the decided queue entries. The settings, the MCP token and the
  templates stay.
- Delete my account deletes the same and also the settings and the MCP token.
  It then logs the CLI out and removes the account from bwtidy.

Both Delete buttons act on the open account alone and ask you to type your
email first. While entries are pending they ask whether to write them first
or drop them. Write first writes your unsaved edits like Commit now and
deletes nothing when that write fails. Drop deletes the pending entries too.

An agent's proposal is never written without your approval. With Write first
Delete my data keeps the pending proposals, and also the backups that a
pending restore proposal needs. Delete my account always drops them. While a
write runs both buttons refuse and ask you to try again.

## Statistics

Statistics opens from Pattern limits and statistics on the Datatypes tab. It
shows how close values and patterns come to the limits of the datatype
checks. bwtidy keeps these numbers in memory for this session only.

![The Limits table of the Statistics page](../images/reference-statistics-limits.png)

Each account has its own numbers. They start empty at each login and a
logout clears them. Every reload of the vault scores all values again and
replaces the rows. The page never holds a value or a character of one, only
lengths and counts. An agent cannot reach it through MCP.

- Limits lists the limits of the checks:
    - the longest pattern
    - the largest repeat count
    - the most states
    - the deepest nesting
    - the longest value bwtidy checks
- Datatypes gives the size of each datatype in States, Largest repeat and
  Shortest match. It counts the values the datatype scored and those that
  were too long, with each URI as one value. The time of the slowest value
  and of the last reload in ms come last. A datatype's counts start over when
  its pattern changes. A broken datatype is not listed.
- Scored values lists the slowest 500 values scored with a row per item and
  column. It shows the value's length (never the value) and its distance from
  the format. The largest repeat it used comes next and then the steps and
  the time. The slowest come first and a click on a header sorts by that
  column. A `login.uris` cell has one row with its longest URI and the
  summed steps and time. The values you try in an editor are not counted.

## About

About bwtidy opens the About page. It shows the version and the license with
a link to the source code. Another link leads to the Works for me discussion
on GitHub. The page also thanks the projects bwtidy is built on and lists
their packages with their licenses.

bwtidy is licensed under the MIT license.

If bwtidy works for you, a thumbs up in Works for me helps others decide. A
comment helps even more. Name your bwtidy version and whether you use
Bitwarden or Vaultwarden. Say roughly how many items your vault has. Only what
you post there is shared. bwtidy itself sends nothing.

![The About page](../images/about-page.png)

The version follows [Semantic Versioning 2.0.0](https://semver.org) as
MAJOR.MINOR.PATCH with pre-releases as `-alpha.N`, `-beta.N` and `-rc.N`.
[Road to 1.0](../explanation/road-to-1.0.md) says what the beta promises on the
way to 1.0.0.

The About page shows the version and then the commit the running image was
built from, as in `Version 0.1.0-alpha.1 (261111 7db8830)`. The app bar shows
the short commit faintly after the title (`7db8830`).

## Login pages

The account form, the vault login and the unlock come before the app (see
[Logging in](../explanation/login.md)). Until someone has logged in with any
account they show a note "Before you start" above the form. It links to the
note on how bwtidy is made in the README on GitHub and to the Works for me
discussion. The
form under it works as usual. After the first login of any account the note
never shows again. It comes back only when every account is deleted, as on a
fresh start.

The account form fills in the server and email that you last typed in this
browser, or else those of the account in use. Continue and Log in stay
disabled while the server or the email is empty.

The eye at the end of the master password field shows what you type until
the form is sent. Your password manager may fill in these three forms. Every
other input of bwtidy edits vault data, so it asks password managers to stay
out. Bitwarden, 1Password, LastPass and Dashlane honor that, and so does the
browser's own manager. Under the unlock and the vault login the page names the
account with Switch account to pick another one. The vault login shows
the account's server and email read-only.

![The account form with the server and email filled in and Continue outlined](../images/tutorial-account-form.png)

## App bar

- bwtidy (the title) goes to the Vault.
- The links to the four pages come next and the open page is underlined.
  Its link does nothing when clicked.
  Queue's number counts the pending entries. Its tooltip says how many are
  your unsaved edits and how many are an agent's proposals.
- Commit now writes your unsaved edits at once. It is there while you have
  some.
- A spinner shows while a write runs. Hover it to see the step of the write.
- The account shows the email of the open account. It adds the server's host
  when that is not bitwarden.com.

In a narrow window the items of the app bar wrap onto more rows in the same
order. The toolbars of the pages wrap the same way.

### MCP

- MCP switches the MCP server on or off for this session. It is green while
  on and the app bar takes on a red tint.
- MCP token shows when the token was made, when it expires and when it was
  last used. It has Create (or Replace) and Remove. A chip next to it warns
  before the token expires. Create and Replace open a dialog with the new
  token and the MCP URL, each with a Copy button. The token shows only once.
  The dialog also links to how to connect your client.

![The MCP token dialog with the token and the MCP URL, and the outlined link to how to connect your client](../images/mcp-token-dialog.png)

[Connect an MCP client](../how-to/mcp.md) explains how to use both.
[What an agent can do](../explanation/mcp.md) says what they give an agent
and [MCP tools](mcp-tools.md) lists what it can call.

### Color mode

The color mode button opens a menu with the choices System, Light and Dark.
Its icon is a monitor, a sun or a moon to match the choice. System follows the
browser's color scheme, also when it changes while the page is open. The
choice is kept in this browser for every account. The login pages and the
grid follow it too. A border marks each text field even when it is empty
and the focus is elsewhere.

### Log out

Log out asks first. By default it ends the bwtidy session and keeps the
Bitwarden CLI logged in. With "Also log out of Bitwarden" checked it logs the
CLI out too. The next login then runs the vault login again and
bitwarden.com may email a new device code. Only a running session can log
the CLI out. When the session already ended the page asks you to unlock
first. bwtidy tries to write your unsaved changes before you are logged out.
[Logging in](../explanation/login.md#the-session) explains the session and
its end.

![The Log out dialog with Also log out of Bitwarden](../images/reference-log-out.png)

### More actions

The three dots at the right end of the app bar ① open the More actions
menu.

![The app bar with the three dots button outlined and numbered 1](../images/more-menu-closed.png)

The menu holds Settings, Switch account (while an account is open) and About
bwtidy ②. Settings opens the [Settings](#settings) page. Switch account
tries to write the edits that wait, ends the session and takes you back to the
account form. About bwtidy opens the [About](#about) page.

![The open More actions menu with About bwtidy outlined and numbered 2](../images/more-menu-open.png)

## Keyboard

Everything works without a mouse. Tab and Shift+Tab move between the
controls and every control shows a ring while it has the focus. Escape closes
a menu or a dialog and the focus goes back to what opened it.

The first Tab on a page shows Skip to main content at the top left. Enter on
it jumps past the app bar to the page itself.

The grid is one stop for Tab. Inside it the arrow keys move from cell to cell
and from the headers down into the rows. Tab leaves the grid.

| Key | In the grid |
| --- | --- |
| Arrow keys | Move to the next cell or header |
| Enter or typing | Edit the cell (see [Cells](#cells)) |
| Enter on a header | Sort by the column |
| Space | Tick the row for the [selection bar](#selection-bar) |
| Context menu key or Shift+F10 on a cell | Open the [cell menu](#cell-menu) |
| Context menu key or Shift+F10 on a header | Open the [header menu](#header-menu) |
| Escape | Stop editing and keep the old value |

A screen reader hears the marks a cell shows in color once the cell has the
focus, such as a change waiting in the queue or a field on your To fill in
list. It hears a revealed value and Hidden in place of the dots of a masked
one. A write that starts or ends is said aloud, and so are new proposals from
an agent. Every write that ends is said, also a quick one such as an approve on
the [Queue](#queue) page.
