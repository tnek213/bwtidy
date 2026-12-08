# How a write flows

Every edit of the vault goes through one write path, and almost every one
passes the review queue first. So the checks, the backup and the change log
hold for every edit, whether it comes from the grid or from an agent. This
page follows a grid edit from the cell to a reload in the browser. The picture
shows a successful batch of cell edits. The text below follows the batch and
explains how failures settle.

```plantuml alt="A grid edit is queued, approved by the auto-commit and written by the write path one operation at a time, and the browser refetches once the commit has settled"
@startuml
hide footbox
skinparam defaultFontName sans-serif
skinparam shadowing false
participant "Browser" as Grid
participant "AutoCommit" as Auto
participant "ReviewQueue" as Queue
database "SQLite" as DB
participant "WritePath" as Path
participant "BackupKeeper" as Keeper
participant "bw serve" as Bw
Grid -> Queue: POST /api/queue via the API
Queue -> Queue: validate
Queue -> DB: pending entries
== auto-commit ==
Auto -> Queue: approve pending UI entries
Queue -> DB: approved
Queue -> Path: one batch
Path -> Bw: sync and load
Path -> Path: validate again
Path -> Keeper: backup
Path -> Bw: sync and load again
opt vault fingerprint changed
  Path -> Path: validate again
end
loop every operation in this batch
  Path -> Bw: GET item
  Path -> Path: check
  Path -> Bw: PUT item
  Path -> DB: change log row
  Path -> Queue: on_applied
  Queue -> DB: applied
end
Path -> Bw: sync and reload
Path ->> Keeper: start background backup
Path --> Queue: batch result
== settle ==
Queue -> Queue: count commit
Queue --> Auto: outcome
Grid -> Auto: auto-commit status
Auto --> Grid: commitCount
Grid -> Grid: refetch
@enduml
```

## The steps

AG Grid runs with `readOnlyEdit`, so an edit in a cell becomes an operation
(`grid/useCellEvents.ts` with the builders of `api/operations.ts`).
`grid/writer.ts` posts it to `POST /api/queue` (`api/queue.ts`). The route
(`api/queue.py`) parses the operations and hands them to `ReviewQueue`.

On arrival `queue/intake.py` checks every operation of the batch with
`validate` (`writes/check.py`) on the vault in RAM before it stores any. A
refusal answers 409 or 422 and stores nothing. Otherwise the hidden identity
(`vault/hidden.py`) encrypts each secret value and the batch is stored as
pending entries in one transaction (`db.py`). The grid shows the queued values
as an overlay (`grid/queued.ts`).

The auto-commit (`queue/autocommit.py`) approves every pending UI entry once
the oldest is old enough or enough are pending. It runs one commit at a time.
Then `approve` (`queue/commit.py`) marks the entries approved with the diff they
show (`queue/view.py`). It decrypts their hidden values into RAM and hands the
operations to the write path as one batch.

Under its lock the write path (`writes/path.py`) syncs bw serve and loads the
vault (`vault/cache.py`) before it runs `validate` again. Then it takes a
backup from `backups/keeper.py`. That is the newest backup when it holds the
vault as it is or else a new one (`backups/collect.py`). Delete and the
retention keep it until the batch ends. One more sync and load follow, and the
check runs again when the vault changed.

The write path then applies one operation at a time using its handler in
`writes/` and the steps in `WriteContext`. For a cell edit it GETs the item
and checks it against the chain of own writes (`vault/own_writes.py`) and
what the grid showed. It checks the secret rules (`writes/rules.py`) and
changes only the touched leaves before it PUTs the whole item. Each write
gets a change log row (`db.py`). A successful write marks its queue entry
applied at once (`queue/commit.py`).

At the end of the batch `writes/path.py` reloads the vault and starts a
background backup after the operation loop, even when a write failed.
Then `queue/commit.py` settles the batch. A conflict or an invalid operation
that the check found fails the entries it blames. The queue tries the rest
again. A write that fails midway fails its entry and puts the later ones
back to pending. The queue counts the settled commit.

In the browser `commit/AutoCommitProvider.tsx` polls the auto-commit's status
(`GET /api/queue/auto-commit`). Once the commit count has changed and no
commit runs, it refetches the grid and the other pages' data and reports the
failed entries.

## The other ways in

An edit can also come in four other ways:

- A tool note section save covers the templates and the datatypes as well as
  the generator and the to-fill list. It is a UI entry of single changes
  (`api/sections.py` and `queue/intake.py`) whose commit the route starts at
  once. Its write applies the changes to the note as it is then
  (`writes/saves.py` and `writes/note.py`), so two saves never undo each
  other. Every read of a section under way folds the pending saves over the
  cached note (`queue/sections.py`).
- An MCP proposal comes from a propose tool (`mcp/propose_tools.py`). The tool
  builds the operation and its summary and queues it through `AgentVault`
  with the source mcp. The check on arrival refuses any secret value. The
  auto-commit never takes it, so the user approves it on the Queue page
  through the same approve.
- The tool note's rename back and keep name (`POST
  /api/tool-note/rename-back` and `POST /api/tool-note/keep-name` in
  `api/templates.py`) call the write path directly without the queue.
- `POST /api/operations` (`api/operations.py`) calls the write path directly
  without the queue, for scripts and test setup.

Every way in meets the tool note guard (`check_tool_note` in
`writes/check.py`), which refuses any operation that touches the note. Only
bwtidy's own writes of the note pass: a queued section save, rename back and
keep name. Each says so in its call to the write path, so the guard never
judges by a column of the operation.

## Rules of the write path

These decisions hold for every write, and a new kind of operation keeps them:

- An item is written by a `GET` of the whole item and a `PUT` of the whole
  object with only the touched leaves changed. So the passkeys and password
  history survive, and so do the attachments and the fields that bwtidy does
  not know.
- A change of an item's type is never a `PUT` with a new `type`. The write
  creates a new item with the mapped values, copies the attachments and moves
  the old item to the trash (`writes/create.py`). A move into the personal
  vault works the same way.
- Nothing is deleted for good but an empty folder and the old file of an
  attachment rename, since Bitwarden has no trash for an attachment. Every
  other delete moves the item to the trash.
- The backend reaches the server only through `bw serve` and never calls the
  server's API around it.
- The chain of own writes holds only what the write path wrote itself
  (`vault/own_writes.py`). So it never hides a change made elsewhere.
