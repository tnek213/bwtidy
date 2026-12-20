# Restore a vault from a backup

Written for bwtidy COMMIT. The project is at <https://github.com/tnek213/bwtidy>.

This page is for when your vault on a Bitwarden or Vaultwarden server is gone
or badly broken. The account may be lost or most items deleted, or you may be
moving to a new account. You import a backup's exports into an empty account
and put the attachments back. Every item comes back as a new item with a new
id (see [What does not come back](#what-does-not-come-back)).

> [!TIP]
> When only a bwtidy change went wrong and the vault is otherwise fine, use
> Restore on that change's row in bwtidy's Change log instead.

Every backup holds this page as `RESTORE.md` and the script `restore.py` that
does the restore. The repository has them as `docs/restore.md` and
`docs/restore.py`. You decrypt and unzip the backup by hand. Then you run the
script, which asks its questions and does the rest. It needs Python 3.8 or
later with its standard library and the Bitwarden CLI, which it helps you
install when it is missing.

## What a backup holds

A decrypted backup holds these files.

```text
backup.zip                    the backup FILE.zip.age, decrypted
├── personal-export.zip       data.json (bw import takes it) and attachments folders not to use
├── org-<orgId>-export.json   one per organization
├── item-attachments/
│   └── <itemId>/
│       └── <fileName>        every attachment by the id of its item
├── raw/
│   ├── items.json            every active item as bwtidy saw it, the archived ones left out
│   ├── trash.json            the trash, which no export holds, the archived items left out
│   ├── archived.json         every archived item, also those in the trash
│   ├── folders.json
│   ├── collections.json
│   └── organizations.json
├── RESTORE.md                this page
└── restore.py                the script that restores the backup
```

The `attachments` folders in `personal-export.zip` are filed by item name, so
they lose the files of items with the same name. The script takes attachments
from `item-attachments` only. When an item has two attachments with the same
file name, the second one is stored as `<attachmentId>-<fileName>`.

The script uploads an attachment only when its file name is a plain file name
on your system, with no folder, drive or `..` in it. It reports any other as
not uploaded and reads or writes no file for it. On Windows that includes a
name with `\`, which a vault app on Linux or macOS allows.

`raw/archived.json` also holds the archived items of an account without
premium, such as one whose premium ended. bw lists no archived item without
premium and no export holds a trashed one. So the ids come from bw's CLI state
and each item is fetched by id, its attachments like the others.

## Which master password opens a backup

A backup is encrypted with `age`, and its passphrase is the master password
the backup was last encrypted with. That is the master password you had when
bwtidy wrote the backup. It is a later one when you typed an earlier master
password in bwtidy to re-encrypt the backup. The Change log shows the Restore
of a backup that needs an earlier master password in yellow. bwtidy keeps no
copy of your master password, so you need to remember the one a backup needs.

Earlier versions of bwtidy kept the master password in the hidden fields
`backup-password` and `older-backup-passwords` of the bwtidy note. A backup
made by such a version holds that note with those fields. It is a secure note
named `bwtidy` unless you renamed it. Once a backup opens, the script says
when it has these fields and shows them only when you ask. They may open older
backups of the same time.

## Get Python and age

You need `age` and Python 3.8 or later. Use the commands for your system.
The [age installation guide](https://github.com/FiloSottile/age#installation)
lists other ways to get `age`.
[Python downloads](https://www.python.org/downloads/) has installers for
Windows and macOS.

Linux:

```sh
# Debian 12 or later and Ubuntu 22.04 or later
sudo apt install age python3
# Fedora
sudo dnf install age python3
# check age
age --version
# check Python
python3 --version
```

macOS:

```sh
# age from Homebrew (https://brew.sh)
brew install age
# Python from Homebrew
brew install python
# check age
age --version
# check Python
python3 --version
```

Windows:

```powershell
# age
winget install --id FiloSottile.age
# the Python install manager, which brings the py command
winget install 9NQ7512CXL7T -e --accept-package-agreements --disable-interactivity
# check age in a new PowerShell window
age --version
# install Python from a new PowerShell window
py install 3
# check Python
py --version
```

## Decrypt the backup

Pick the newest backup from before the loss. bwtidy keeps each one as
`HOST/EMAIL/<UTC timestamp>.zip.age` under its backups mount. `HOST` is the
server (`vault.bitwarden.com` for the default one) and `EMAIL` is the
account's email in lowercase. The mount is `/backups` in the container,
which is the volume `bwtidy-backups` or the host directory that
`BWTIDY_BACKUPS` names. A copy from a backup tool works the same.

The decrypted files hold every secret in plain text. On Linux the commands
use `/dev/shm` when it is writable. That keeps the files in RAM. On other
systems they use the temporary folder. Replace the quoted example path with
the path of your backup. `age` asks for the passphrase. The script offers to
delete the restore directory at the end.

For a backup made before archived items were kept, pause after decryption.
Follow the migration instructions below before unzipping it.

Linux:

```sh
# use RAM when available
base=${TMPDIR:-/tmp}
# choose /dev/shm when writable
[ ! -w /dev/shm ] || base=/dev/shm
# create the restore directory
D=$(mktemp -d "$base/bwtidy-restore.XXXXXX") &&
# enter it
cd "$D" &&
# decrypt your backup
age -d -o backup.zip "/path/to/FILE.zip.age"
```

macOS:

```sh
# create the restore directory in the temporary folder
D=$(mktemp -d "${TMPDIR:-/tmp}/bwtidy-restore.XXXXXX") &&
# enter it
cd "$D" &&
# decrypt your backup
age -d -o backup.zip "/path/to/FILE.zip.age"
```

Windows:

```powershell
# choose a new name in the temporary folder
$D = Join-Path $env:TEMP ("bwtidy-restore." + [IO.Path]::GetRandomFileName())
# create the restore directory
New-Item -ItemType Directory -Path $D -ErrorAction Stop | Out-Null
# enter it
Set-Location -LiteralPath $D -ErrorAction Stop
# decrypt your backup
age -d -o backup.zip "C:\path\to\FILE.zip.age"
```

### Migrate a backup made before archived items were kept

If your backup predates archived item support, decrypt it as above. Before
unzipping it, use `scripts/migrate-backup` from a bwtidy source checkout.
Run it with the Python interpreter from an already installed bwtidy backend
environment. The command works offline and takes two local paths.

```text
python scripts/migrate-backup /path/to/backup.zip /path/to/migrated.zip
```

The destination must be a new file on a filesystem that supports hard links.
The command keeps the source ZIP and adds an empty archived-items listing
to the copy. Any archived items missing from the original backup are still
missing from the copy.

For the vault restore, unzip the migrated file in place of `backup.zip`. Both
ZIPs contain plaintext vault data.

To restore from bwtidy's change history, encrypt the migrated ZIP with your
current vault password.

```text
age -p -o migrated.zip.age migrated.zip
```

Keep the original encrypted backup outside the active backup directory. Put
the new encrypted file there under the backup name recorded in change history.

## Unzip the backup

Once decryption succeeds, unzip `backup.zip` in the restore directory.

Linux:

```sh
# unzip the backup
python3 -m zipfile -e backup.zip .
```

macOS:

```sh
# unzip the backup
python3 -m zipfile -e backup.zip .
```

Windows:

```powershell
# unzip the backup
Expand-Archive -LiteralPath backup.zip -DestinationPath .
```

Keep `backup.zip` in the restore directory until the script is done. Windows
and macOS ignore the case of file names by default. There two attachments of
one item whose names differ only in case unzip into one file, and Expand-Archive
reports that the file exists. The script finds such files and reads these
attachments from `backup.zip` instead, with their own names and bytes.

Windows also does not allow some file names that a vault app on Linux or macOS
can upload. Unzipping on Windows changes or skips the files of such names:

- a name with any of `:` `*` `?` `"` `<` `>` `|` `\`
- a name that ends in a dot or a space
- a device name such as `CON` or `NUL.txt`

The script reads these attachments from `backup.zip` too. The Bitwarden CLI
names an attachment after its file, so the script cannot upload them from
Windows. It lists them instead. Copy the restore directory to Linux or macOS
and run the script again there to upload them.

Keep the original encrypted backup too. If the unzipped backup has no script,
copy `docs/restore.py` from a current bwtidy checkout into the restore
directory.

## Run the script

> [!WARNING]
> Import into an empty account. That is a new account or the old one emptied
> with Purge vault on the My account page of Settings. An import into a vault
> that has items adds the backup's items next to them and replaces nothing.

Organization items go into organizations you own. Each organization of the
backup needs one in the account with the name it had in the backup. Each of
these organizations must be empty as well. The CLI cannot create an
organization, so create the missing ones in the web vault. Rename an existing
one whose name changed. The names must also be unique in the backup and in the
account.

Run the script in the restore directory.

Linux:

```sh
# restore the backup of this directory
python3 restore.py
```

macOS:

```sh
# restore the backup of this directory
python3 restore.py
```

Windows:

```powershell
# restore the backup of this directory
py restore.py
```

The script prints one line for each step as it starts and a short result with
counts. A line that starts with `!` is a problem. The script shows legacy
password fields only on request.

It first checks for the Bitwarden CLI (`bw`) and tells you how to install it
when it is missing. On Windows it starts an npm install of bw with Node.js
directly instead of through `bw.cmd`. It keeps bw's state in `bw-state` in
the restore directory, apart from any CLI state on the machine. Then it asks
for your server (`https://vault.bitwarden.com` unless you self-host) and the
email of the account you restore into. bw asks for the master password and any
code of two-step login. For a new device bitwarden.com mails you a one-time
code.

If you pass an unlocked session through `BW_SESSION` and
`BITWARDENCLI_APPDATA_DIR`, its account must match any server or email you
pass on the command line. The script uses a temporary copy of CLI state
from outside the restore directory.

The script checks that the account and its organizations are empty. When the
account holds something it says how much and imports only after you answer
yes. When an organization is missing it names it and waits while you create or
rename it in the web vault. You can also leave it out.

Then it imports the personal export and each organization export into the
organization of the same name. The import gives every item a new id. The
script finds each backup item again among the imported items by its content
to put back what the exports leave out. That is the folder and favorite flag of
each organization item and every attachment.

It asks whether to bring back the trash, which no export holds. The items of
the trash come back as personal items in no folder, active or archived as they
were. Move them to the trash in the web vault if that is where they belong.

At the end it counts the items and attachments of the account and of the
backup and says whether they match. It also offers to log bw out and to delete
the restore directory with every decrypted file.

Run the script again in the same directory and with the same account after
fixing a problem. It skips completed imports and retries missing
attachments and organization item settings. When several attachments on a
backup item share a name, the script compares their contents with the files
already in the vault. If it cannot read those files it reports the problem
and leaves that name for the next run. Any extra files stay in the vault.

To restore into a different account, unzip the backup into a new directory.
Run `python3 restore.py --help` or `py restore.py --help` on Windows to see the
options.

If the script cannot pair an item, use the backup item id from the message
to find it in `raw/items.json`, `raw/archived.json` or `raw/trash.json`.
Open those files in a private editor. Compare the item to candidates in
the web vault. Its files are in the subdirectory of `item-attachments`
named for that id. Restore the original file name before uploading a file.

Then log bwtidy in to the restored account. If the account changed, first use
Log out in bwtidy with "Also log out of Bitwarden" checked.

### A run that stops during an import

A run can stop while bw imports an export or the trash. The connection may
drop or you may press Ctrl+C. The server may have finished the import by then.
So before each import the script saves in `restore-progress.json` how many
items the personal vault or the organization holds and how many the import
adds.

The next run counts the items again before that import. When the import is
all there it goes on without importing again. When nothing of it is there it
imports it again. It also skips the question about an account or organization
that is not empty, as the earlier run already had your answer.

Any other count means the import is partly there or the items changed since.
The script then stops and names both counts. Delete the items the import
added in the web vault until the count from before remains. Then run the
script again in the same directory. To start over instead, empty the account
with Purge vault and run the script again.

### An account without premium

Bitwarden takes an attachment of a personal item only from an account with
premium. The script marks each such attachment as needing premium and does not
upload it. The items themselves are all there and so are the attachments of
organization items.

To get the files back give the account premium and run the script again. It
uploads only what is missing. You can also move those items into an
organization in the web vault. Then upload their files from `item-attachments`
by hand.

## What does not come back

The test `backend/tests/integration/test_backup_import.py` in the repository
checks this on the dev vault:

- Every id is new, for items and attachments as well as folders and
  collections. bwtidy's Change log names the old ids, so its Restore buttons
  cannot find the restored items.
- `creationDate` and `revisionDate` are new.
- Organization items land in the organization of the same name. They go into
  its collections of the same names. Its members, groups and policies are not
  in the backup.
- The trash comes back without its deletion dates, as items outside the
  trash.
- An archived organization item comes back unarchived, as an organization
  export does not say which items you archived. Archive it again in the web
  vault.

Everything else comes back as it was:

- every value of every item, including custom fields of every type and with
  duplicate names or trailing spaces
- passkeys and password history
- favorites and master password reprompt
- which personal items are archived, also among the trash
- folders and collections by name, the empty ones too
- which item is in which folder and collections. The script puts back the
  folders and favorites of organization items, which no export holds.
- every attachment with its file name and bytes

A backup holds no Sends and no organization settings. It also leaves out
account settings such as two-step login, emergency access and devices.
