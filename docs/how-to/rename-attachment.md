# Rename an attachment

This guide renames the attachment ca-notes.txt of the demo item Internal CA
to ca-readme.txt. You rename an attachment of any other item the same way.

> [!TIP]
> An agent connected through [MCP](mcp.md) can do this too. Ask it something
> like "Rename the attachment ca-notes.txt of Internal CA to ca-readme.txt."
> Then approve its proposals on the [Queue](../reference/ui.md#queue) page.

## Rename the file

1. Right click the attachments cell of Internal CA. Pick Rename attachments
   in the Cell part of the menu.

    ![The cell menu of the attachments cell of Internal CA with Rename attachments outlined](../images/rename-attachment-menu.png)

2. A dialog lists the item's attachments by file name. Click Rename next to
   ca-notes.txt.

    ![The dialog Attachments of Internal CA with the Rename button of ca-notes.txt outlined](../images/rename-attachment-dialog.png)

3. Type ca-readme.txt in the field ① in place of the old name. Then click
   Save ②.

    ![The dialog Attachments of Internal CA with ca-readme.txt typed in the field outlined as 1 and the Save button outlined as 2](../images/rename-attachment-new-name.png)

4. Open the dialog again from the cell menu. It says the rename to
   ca-readme.txt is queued and the attachment's Rename button stays off.

    ![The dialog Attachments of Internal CA with the note that the rename to ca-readme.txt is queued outlined](../images/rename-attachment-queued.png)

## When Save stays off

Save stays off for an empty name or a name with a slash or a backslash. It
also stays off for the name the attachment has now. The name of another
attachment of the item is taken too, even in other letter case (Straße.txt
and STRASSE.txt count as one name). You can still change the case of the
attachment's own name. Once you type, the reason Save is off shows under the
field. Cancel keeps the old name and Close leaves the dialog without a change.

## How the rename is written

Save closes the dialog and puts the rename in the queue like any other edit
(see [How edits are saved](../explanation/edits.md)). The dialog says the
rename is queued until it is written.

bwtidy cannot change a file name in place. The write uploads the file under
the new name and then deletes the old one, so the attachment gets a new id.
The backup taken before the write holds the old file. Restore on the
rename's row in the [Change log](../reference/ui.md#change-log) asks first
and then queues a rename back to the old name. The dialog never shows or
fetches a file's contents.
