# Find and merge duplicate items

bwtidy does not look for duplicate items by itself. The grid shows your whole
vault in one place though, so duplicates are easy to spot. This page shows
how you find them and fold one into the other. It also shows how you clean
up plain copies.

You can follow it on a fresh [demo](run-demo.md) vault. It uses two pairs of
items there. Bookstore (old) holds a URI and a note that Bookstore lacks.
Pizza place (copy) is the same as Pizza place.

> [!TIP]
> An agent connected through [MCP](mcp.md) can do this too. Ask it something
> like "Find duplicate items for the bookstore and the pizza place. Merge the
> old bookstore into the other one and trash the pizza copy." Then approve its
> proposals on the [Queue](../reference/ui.md#queue) page.

## Spot the duplicates

1. The Vault page sorts the grid by `name` ①. Duplicates end up next to
   each other, as Bookstore and Bookstore (old) do. Click the header of
   `login.uris` or `login.username` to sort by it instead. That finds copies
   saved under different names.

    ![The grid sorted by name with the name header outlined as 1 and the names Bookstore and Bookstore (old) outlined next to each other](../images/merge-duplicates-sorted.png)

2. Type `bookstore` in Search ① to narrow the grid to that site. Search looks
   in every text cell but never in a secret one.
3. Turn on Hide empty columns ② in the
   [toolbar](../reference/ui.md#toolbar). Only the columns that hold a value
   in the shown rows stay, which makes two rows easier to compare.

    ![The grid searched for bookstore with Search outlined as 1 and Hide empty columns outlined as 2 above the rows Bookstore and Bookstore (old)](../images/merge-duplicates-search.png)

bwtidy does find custom field names that differ only in case or spaces, with
Merge near duplicates… in the [header menu](../reference/ui.md#header-menu).
That merges columns and not items.

## Merge one item into another

Pick the item to keep as the target. The other one is the source, which goes
to the trash after the merge. Here Bookstore (old) is the source and
Bookstore the target.

1. Right click any cell of Bookstore (old) and pick Merge into item…
2. In Target item ①, type `Bookstore` and pick it from the list. The list
   shows each item's type and folder to tell items with the same name apart.
3. The table lists each value of the source. For each one pick a column of
   the target or pick Don't move. The column on the right shows what the
   target holds there now.
4. Check the values the target already has. bwtidy picks the same column
   when it is free in the target. Otherwise it picks a custom field named
   after the value, such as `fields.username`. Pick Don't move for a value
   the target already holds and you get no extra field. Bookstore has the
   same username and password, so pick Don't move for `login.username` ②
   and `login.password`.
5. For `login.uris` ③ pick Add to the list to keep the target's URIs and add
   the source's, or pick Replace. Add to the list is the default and skips
   a URI the target already has. The note goes into the free `notes` of
   Bookstore.
6. Click Merge ④.

![The Merge dialog of Bookstore (old) with Bookstore as Target item outlined as 1, Don't move for login.username outlined as 2, Add to the list for login.uris outlined as 3 and the Merge button outlined as 4](../images/merge-duplicates-dialog.png)

Merge stays off while two values go into the same column. The dialog also
warns when a value replaces one the target has or when a hidden value would go
into a column that is not secret.

The merge waits in the queue like any other edit. The write takes a backup of
your vault first and then moves the values and the source item to the trash
(see [How edits are saved](../explanation/edits.md)).

## What stays with the source

Values you leave at Don't move stay in the source item, so they are in the
trash and in the backup. The same goes for what a merge never moves:

- the passkeys and the password history
- the attachments
- the folder, the collections and the other columns of the Item group apart
  from `notes`

## Trash plain copies

When a duplicate holds nothing the item you keep lacks, you can skip the
merge and move it to the trash. Pizza place (copy) is such a copy.

1. Type `pizza` in Search to show both rows.
2. Tick the checkbox ① at the start of the row of Pizza place (copy).
3. Click Move to trash ② in the
   [selection bar](../reference/ui.md#selection-bar) below the grid.
4. Check the list in the question and confirm.

![The rows Pizza place and Pizza place (copy) with the checkbox of the copy ticked and outlined as 1 and Move to trash in the selection bar outlined as 2](../images/merge-duplicates-trash.png)

## Undo a merge or a trash

bwtidy never deletes an item. A source item or a copy in the trash comes back
in any vault app (see
[Trash, never delete](../explanation/edits.md#trash-never-delete)). Each write
also takes a backup of the vault as it was before. To get back the target's
old values, take them from that backup (see
[Restore a vault from a backup](../restore.md)).
