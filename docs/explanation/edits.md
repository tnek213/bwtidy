# How edits are saved

Nothing you do in the grid reaches your vault at once. Every edit goes into
a queue first, whether you change a cell or save a template. A dialog and a
merge queue their edits the same way. bwtidy writes the queue in batches and
takes a backup before each one. This page explains what a write does to your
vault and how you undo one.

## The queue and the auto-commit

An edit shows in the grid at once on an amber background, and the app bar
shows Commit now. Nothing in the web UI waits for a write. A dialog closes as
soon as its edit is queued. An edit that does not fit the vault is refused
right away with its reason, and nothing of it is queued.

The auto-commit writes all waiting edits together 180 seconds after the
oldest one or as soon as 20 wait. You change both numbers in the Auto-commit
box on the Queue page. Commit now writes the waiting edits at once, or right
after a write that already runs. A save on the Types page or of the generator
settings skips the wait and is written right away.

The amber background stays until the write is done and the grid has
reloaded. So a cell never flips back to its old value while it is written.
Edits you make during a write wait for the next one.

A write without a backup or without a reachable vault cannot run and leaves
the edits in the queue. The red message names the reason and the auto-commit
tries again 30 seconds later.

When you log out or switch account, bwtidy tries to write the waiting edits
first. The same happens when your session times out. That write gives up
after 60 seconds. An edit that could not be written then stays in the queue
and the next unlock tries it again at once. The same goes for edits that
wait when bwtidy restarts.

An agent's proposals wait in the same queue. The auto-commit never takes
them, so they are written only when you approve them (see
[What an agent can do](mcp.md)). The only writes that skip the queue are a
few to the bwtidy note (see
[How bwtidy writes it](tool-note.md#how-bwtidy-writes-it)).

## What a write does

A write first syncs with the server so that bwtidy sees changes made in
other vault apps. It then checks each edit against the item as it is
now. An edit fails as a conflict when its item changed elsewhere since you
made it, and nothing of that edit is written. The other edits go on without
it. Such a change gives the item a new revision date or changes its folder,
favorite or collections.

Next comes a backup of the whole vault as it is now. When the vault has not
changed since the newest backup, bwtidy reuses that one. Without a backup
nothing is written and the edits stay in the queue. The backup can take a
while, so the write syncs and checks once more after it.

A short limit for an account whose premium ended: bwtidy cannot take a
backup while a personal item has an attachment. Bitwarden lets only accounts
with premium download attachments of personal items, and a backup needs
every attachment. The write is refused with a message that names the item
and says why. Nothing is written and the edits stay in the queue until you
renew premium or move or remove those attachments. The reason is shown in
the app, not only in the log. Organization attachments are not affected.

Then the write takes one item at a time. It fetches the item whole and
changes only the values that the edit touches before it puts the item back.
Everything else on the item stays as it was. That includes its passkeys and
password history, its attachments and any field that bwtidy does not know.
Each item gets one last check right before it is written. When an edit fails
there the edits before it stay written and the ones after it wait in the
queue for the next write.

Your server checks too. It refuses a write on an older copy of an item, and
bwtidy shows that as a conflict. bwtidy's own earlier writes never count as a
change made elsewhere. So an edit you make while a write runs never conflicts
with that write. A change made elsewhere in the last few seconds before an
item is written can slip past these checks. That happens mostly to a change of
its folder, favorite or collections. The write then overwrites it.

Last, the write records its changes in the Change log and reloads the vault. It
also starts the next backup in the background.

```mermaid alt="A write syncs and checks the edits, then takes a backup and checks again before it writes the items one at a time and records the changes"
flowchart TD
  queue([Edits in the queue]) --> sync[Sync and check each edit]
  sync -- item changed elsewhere --> conflict[That edit fails as a conflict and the others go on]
  sync --> backup[Take or reuse a backup]
  backup -- no backup --> stay[The edits stay in the queue]
  backup --> again[Sync and check again]
  again -- item changed elsewhere --> conflict
  again --> fetch[Fetch the next item whole and check it]
  fetch -- changed right before --> late[That edit fails and the later ones wait in the queue]
  fetch --> put[Put it back with only the touched values changed]
  put -- more edits --> fetch
  put -- all written --> done[Change log rows, a reload and a backup in the background]
```

While a write runs you can hover the spinner in the app bar to see its step,
such as taking a backup or writing 3 of 5 changes.

## Trash, never delete

Deleting an item moves it to the trash, where any vault app can restore
it. A change of an item's type creates a new item and moves the old one to
the trash. Taking an item out of an organization does the same. In both
cases the passkeys and password history stay with the old item.

bwtidy deletes only two things for good. One is an empty folder that you
delete. The other is the old file of an attachment you rename, once its copy
under the new name is in place. The backup holds that old file. When such a
rename fails halfway, bwtidy deletes its own copy again as long as the old
file is still there.

## The Change log

Each change that a write tries gets a row in the Change log. Changes written
together share their backup. The row says when the write ran and whether
the change came from the grid or an agent. It names the operation and
the items and fields it touched. It also shows the result and the backup
taken before the write. A row never holds a value.

![The Change log with a row of a notes edit and its Restore button outlined](../images/explanation-change-log.png)

Restore on a row puts its items back as that backup holds them, after a
dialog that says what happens to each one. A restore is a write like any
other. It gets a backup and a row of its own, so you can undo it in turn.
An item deleted for good after the backup comes back as a new item without
its passkeys and password history. An item you archived after the backup
stays archived. Without premium Bitwarden cannot keep an item archived when it
is written. The restore of an archived item is then refused until you take it
out of the archive. [The web UI](../reference/ui.md#change-log)
says what Restore does on each kind of row.

## When a write fails

An edit that fails its checks is not written. A red message names the item
and the reason. It shows on whatever page is open, once in each browser. It
also shows for an edit that failed while no tab was open. The grid marks
what changed elsewhere and tints the cells of the other failed edits until
you close the message. The Queue page lists the edit under Failed.

A write can also be cut off, when bwtidy stops or hits an unexpected error.
The edit it was writing then fails as cut off, and its change may or may not
be in the vault. After a stop the edits it had not reached wait in the queue
again. After an unexpected error they fail as cut off too.

There you can retry the edit or dismiss it. Retry writes it again. When the
item changed elsewhere Retry asks you first. The backup keeps that other
change. Dismiss drops the edit. A failed edit loses its secret value when
bwtidy restarts. You then dismiss it and type the value again.

## For developers

Every edit is a queue entry. It is checked on arrival with the same rules
that the write runs, and one write path commits it after a backup. The
section [How a write flows](../architecture/write-flow.md) of the
architecture document leads to the code behind this page.
