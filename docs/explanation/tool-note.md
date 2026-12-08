# The bwtidy note

bwtidy keeps its own settings in your vault. They live in one secure note in
your personal vault, named `bwtidy` unless you give it another name. bwtidy
never keeps it in an organization, where others would see it. So the
settings travel with your vault. Another bwtidy finds your templates there
and so does this one after a reinstall. Every backup holds them as they
were when it was made.

## What it holds

The note's text is one JSON object with a section for each feature:

- `templates` holds your templates from the Types page.
- `datatypes` holds the formats a template field can require.
- `generator` holds the settings of the password generator, both the default
  and those of single items. The setting of an item that is gone or in the
  trash is dropped at the next save of the section.
- `toFill` holds the To fill in list. It names the secret fields left empty
  for you to fill in, with the day each item was added. A field gets on the
  list when a new item or a template leaves it empty or when you mark it.
- `note` holds the name the note should have, as `{"name": "..."}`. Without
  it the name is `bwtidy`, so a note from an earlier bwtidy works as it is.
  [Renaming the note](#renaming-the-note) tells you more.

bwtidy keeps a key it does not know as it is. Text that is not such an
object (after an edit by hand, say) reads as no sections at all. The next
save of a section then starts the text over, and the backup of that save
holds the old text.

The note holds no password. Anyone who sees your unlocked vault sees the
note, so a password in it would be readable by them too. Earlier versions of
bwtidy kept your master password in its hidden field `backup-password`, and
while they re-encrypted backups the older ones in `older-backup-passwords`.
The first login of a newer version uses those fields once and removes them
(see
[The backups after a master password change](login.md#the-backups-after-a-master-password-change)).
An older bwtidy that still runs against the same vault writes the field
again at its login. The next login of a newer version then removes it again.
Removing a hidden field puts its old value in the note's password history,
and `bw serve` cannot take an entry out of it. So the same login then
changes a throwaway hidden field `bwtidy-history-clear` to new random values
until Bitwarden has pushed those entries out (it keeps the newest 5), and
removes the field again. The other entries of the note's password history
go with them.

## How bwtidy writes it

An unlock creates the note when it finds none. An unlock also turns the
note's master password re-prompt on again when it is off (see
[How it is protected](#how-it-is-protected)). It removes the password fields
of an earlier version when it finds them, and clears their values out of the
password history. These writes go straight to `bw serve` without the queue
or a backup, because they run before the session starts. An unlock that
finds the note as it should be writes nothing.

If you archive the note in another vault app, bwtidy still finds it at
the next unlock. Your templates and other settings stay. With premium no
write of bwtidy takes the note out of the archive.

Without premium Bitwarden takes an archived item out of the archive whenever
it is edited, and it cannot archive it again. So the next save of your
templates or settings takes the note out of the archive, and so do the
removal of the old password fields, the clearing of their history and
turning the re-prompt on again. The Types page says so while the note is
archived. Nothing in the note is lost, and bwtidy goes on
with the same note.

Bitwarden lists no archived items for an account without premium. bwtidy then
asks for the note by the id it remembers. If that does not find it, bwtidy
looks through your personal vault export for it. When that export fails, or
the server fails to answer a note it asks for, the unlock stops with an error
that says why. bwtidy creates no second note then. You can try again once
the server answers.

Every other change saves one section through the queue like any edit, with a
backup first. The section is applied to the note as the note is at that
moment, so two saves from two tabs both land. When an item is converted to a
new one its generator setting and its To fill in entry move with it in the
same write. Only the two buttons of [Renaming the note](#renaming-the-note)
skip the queue and they take a backup too.

A field goes on the To fill in list in these cases, for your own edits and
for an agent's proposals you approve alike:

- A new item from a template leaves a required secret field of the template
  empty. An optional field and a field name pattern never go on the list.
- A new login leaves its password empty because Generate a password is off.
  A new card leaves its number and security code empty, and a new SSH key
  its private key. The TOTP goes on the list only when a template requires
  it.
- Apply template adds a required secret field of the template empty.
- You mark an empty secret cell.

The To fill in list keeps itself current. Whenever bwtidy loads the vault it
drops the fields that have a value now, whether you filled them in bwtidy or
in any other vault app. It also drops the items that are gone or in the
trash and every field that is no longer secret on its item. When the list
changed it queues the new list. A save of the list that failed is queued
again at the next load. A stop of the container before the save loses the
fields it would have added.

## How it is protected

In the grid the note's row is grey and read-only. bwtidy refuses every other
edit or restore of the note. You edit the templates on the Types page
instead. bwtidy remembers the note by its id, so a rename loses nothing (see
[Renaming the note](#renaming-the-note)). The Display section of Settings
can hide its row. An agent never sees the note and no list it reads names
it.

bwtidy keeps the note's option Master password re-prompt on. If you turn it
off the next unlock turns it on again. The web vault and the other vault apps
then ask for your master password before they show the note. The re-prompt
does not protect the note everywhere. The Bitwarden CLI and `bw serve` read
it without asking, and so do vault exports and bwtidy itself.

Only a note in your personal vault counts as bwtidy's note. If you move it
into an organization the next unlock no longer finds it and creates a new
empty note. A write at the unlock that finds the note shared refuses and
asks you to move it back to your personal vault. So bwtidy never removes the
old password fields from a shared item. A note of an earlier version that you
moved before its fields were removed shares the password they hold, so keep
it in your personal vault.

## Renaming the note

You can rename the note in any vault app. bwtidy still finds it by its
id, so your templates and the other settings stay. The grid then warns that
bwtidy's note is named "NAME" now and offers two buttons:

- Rename it back gives the note the name it should have again. That is
  `bwtidy` or the name you kept.
- Keep this name makes the new name the one the note should have. bwtidy
  stores it in the `note` section and the warning goes away. The warning
  shows again only when the note gets yet another name.

Either button writes the note at once with a backup first, like every write.

A note that kept a new name is also found by a bwtidy that does not know its
id yet (after a reinstall, say). Its `note` section names it. bwtidy tries
each lookup among active notes first. If none matches then it repeats the
lookups among archived notes outside the trash. An unlock creates a note only
when none of these lookups finds one in either group.

```graphviz alt="bwtidy searches active personal secure notes first and then archived notes outside the trash. In each group it tries the remembered id followed by the name bwtidy and then a note whose note section holds its own name. The first match is the bwtidy note. When no lookup in either group matches an unlock creates a new note named bwtidy. bwtidy remembers the id of the note it settles on."
digraph {
  nodesep=0.4
  ranksep=0.3
  fontname="sans-serif"
  node [fontname="sans-serif" fontsize=13 shape=box style="rounded,filled" fillcolor="#ffffff" color="#5c6bc0" margin="0.12,0.06"]
  edge [fontname="sans-serif" fontsize=12 color="#455a64"]
  start [label="Active notes first, then\narchived notes outside trash" fillcolor="#e8eaf6"]
  id [label="A note with the remembered id?"]
  name [label="A note named bwtidy?"]
  own [label="A note whose note section names it?"]
  new [label="An unlock creates a\nnew note named bwtidy" fillcolor="#fff3e0" color="#e65100"]
  found [label="The bwtidy note\nwith its id remembered" fillcolor="#f1f8e9" color="#558b2f"]
  { rank=same; name; found }
  start -> id
  id -> name [label=" no"]
  name -> own [label=" no"]
  own -> new [label=" no"]
  id -> found [label="yes"]
  name -> found [label="yes"]
  own -> found [label="yes"]
  new -> found [constraint=false]
}
```

## For developers

bwtidy finds the note by its id in `vault/tool_note.py`. Each section of its
notes has a module of its own under `sections/` and is saved through the
write path. The code behind this page is in
[Who writes each kind of data](../architecture/state.md#who-writes-each-kind-of-data)
of the architecture.
