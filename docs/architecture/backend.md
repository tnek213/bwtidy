# The backend's tiers

The backend is the Python package `bwtidy` under `backend/src/bwtidy`. The
gateway and the worker share it, and each takes only what its process needs.
This page shows how the worker's code is stacked, how a lower part calls up
and what each package shows to the others.

## The tiers of the worker

The worker's seven tiers group code by responsibility. Imports can go within
a tier or down to a lower tier. The picture shows them with `main.py` on top
and the gateway beside the Foundation.

```pikchr alt="The worker's seven tiers from Entry on top through Doors, Write flow, Session, Vault model and Bitwarden CLI down to the Foundation in two rows, with their packages as boxes. The gateway stands beside the Foundation with an arrow to each of its rows."
$x0 = 1.4
$w = 5.4
$g = 0.1
$s = 0.5
boxht = 0.36
$y7 = -3 - 0.18 - 0.14 - 0.3

text "Entry" ljust at (0, 0)
box "main.py" wid $w with .w at ($x0, 0)

text "Doors" ljust at (0, -0.5)
box "api/" wid ($w - $g) / 2 with .w at ($x0, -0.5)
move $g
box "mcp/" wid ($w - $g) / 2

text "Write flow" ljust at (0, -1)
box "queue/" wid ($w - $g) / 2 with .w at ($x0, -1)
move $g
box "writes/" wid ($w - $g) / 2

text "Session" ljust at (0, -1.5)
box "worker.py" wid ($w - $g) / 2 with .w at ($x0, -1.5)
move $g
box "session.py" wid ($w - $g) / 2

text "Vault model" ljust at (0, -2)
box "backups/" wid ($w - 4 * $g) / 5 with .w at ($x0, -2)
move $g
box "vault/" wid ($w - 4 * $g) / 5
move $g
box "operations.py" wid ($w - 4 * $g) / 5
move $g
box "sections/" wid ($w - 4 * $g) / 5
move $g
box "items/" wid ($w - 4 * $g) / 5

text "Bitwarden CLI" ljust at (0, -2.5)
box "bw/" wid $w with .w at ($x0, -2.5)

text "Foundation" ljust at (0, (-3 + $y7) / 2)
box "config.py" wid ($w - 2 * $g) / 3 with .w at ($x0, -3)
move $g
box "login_state.py" wid ($w - 2 * $g) / 3
move $g
F1: box "stats/" wid ($w - 2 * $g) / 3
F2: box "version.py, protocol.py, logs.py, timing.py, validation.py," \
  "passphrase.py, mcp_token.py, db.py, patterns/" \
  wid $w ht 0.6 with .w at ($x0, $y7)

G: box "gateway/" wid 1 ht 1.1 with .w at ($x0 + $w + 0.7, (-2.82 + $y7 - 0.3) / 2)
arrow from (G.w, F1) to F1.e
arrow from (G.w, F2) to F2.e
```

The tiers group the fifteen rungs of the contract "Layers of the worker" in
`backend/pyproject.toml`. That contract orders every package strictly, so a
module can import down the stack. Modules within one package can also import
each other. The entries sharing a rung are independent of one another.
The table shows how each tier maps to the contract:

| Rung | Modules | Tier |
| --- | --- | --- |
| 1 | `main.py` | Entry |
| 2 | `api/` | Doors |
| 3 | `mcp/` | Doors |
| 4 | `queue/` | Write flow |
| 5 | `writes/` | Write flow |
| 6 | `worker.py` | Session |
| 7 | `session.py` | Session |
| 8 | `backups/` | Vault model |
| 9 | `vault/` | Vault model |
| 10 | `operations.py` | Vault model |
| 11 | `sections/` | Vault model |
| 12 | `items/` | Vault model |
| 13 | `bw/` | Bitwarden CLI |
| 14 | `config.py`, `login_state.py`, `stats/` | Foundation |
| 15 | the eight basics, `patterns/` | Foundation |

At the top `main.py` is the composition root. Its `create_app` builds every
object and passes the hooks at construction.

The doors come next. `api/` is the browser's door with one route module per
resource. `mcp/` is the agent's door with read tools that hold no secrets and
propose tools that feed the queue. Neither door writes to the vault itself.

The write flow is the queue and the one write path. `queue/` is the review
queue, where every edit becomes an entry that is checked on arrival and
approved into the write path. `writes/` is the one write path.

The session tier holds the session in `session.py` and the worker's life
around it in `worker.py`. Every unlock or lock of `bw` voids the session keys
handed out before it. So nothing but `session.py` unlocks or locks `bw` while
a session runs, and the backups pass on its key.

The vault model is the state and the vocabulary. `backups/` makes a backup,
keeps them and reads one back. `vault/` keeps the account's state in RAM.
`operations.py` holds the operation models and what each touches.
`sections/` holds the tool note's sections and the scoring of an item against
the templates and datatypes. `items/` holds pure functions and models on item
dicts, which know nothing of state or bw.

Below them `bw/` talks to the Bitwarden CLI and knows nothing of the
vocabulary.

At the bottom lies the Foundation. Its lower rung holds the basics. They are
eight flat modules that import nothing of bwtidy and nothing of each other:
`version.py`, `protocol.py`, `logs.py`, `timing.py`, `validation.py`,
`passphrase.py`, `mcp_token.py` and `db.py`. Above them `config.py` and
`login_state.py` as well as `stats/` form a rung of their own. They are basics
too but read other basics, as `config.py` reads the version and
`login_state.py` the names of `protocol.py`. `stats/` holds the usage stats
and reads those names too.

The package `patterns/` shares the rung of the basics. It is the pattern
engine of the datatypes and imports only the standard library. So it stands
alone and is ready to be extracted as a dependency.

## Hooks that call up

A lower rung calls up only through a hook. `main.create_app` passes each hook
when it builds the object, which makes it the one place where the flow of a
session is visible. The hooks are these:

- `SessionHooks` (`session.py`) has four. `on_unlocked` starts the background
  backup, records the login state and clears the pending marker. `before_end`
  commits the pending UI edits. `on_ended` stops the background backup and
  drops the decrypted one. `after_end` makes the worker exit.
- `VaultCache` calls `on_load` to keep the tool note's id, prune the to-fill
  list and refresh the formats.
- `ReviewQueue` calls `on_ui_entry` for the auto-commit's clock and
  `on_written` for the to-fill list.
- `BwServeProcess` calls `on_restart` to unlock the new bw serve.
- `BackupKeeper` asks `queue_in_use` whether a backup is in use. The queue
  answers with `backup_in_use` (`queue/wipe.py`) on the database, so the
  keeper is built before the write path and the queue. The queue in turn gets
  the keeper as a peer of the write path for the account data deletion.

## The surface of a package

A package's `__init__.py` names its theme and takes one of three forms:

- It re-exports exactly what modules outside the package import from it.
  They import from the package (`from bwtidy.writes import WritePath`) and
  never from a module of it. This holds for `bw/` and `vault/` and for
  `backups/`, `writes/` and `mcp/`. It holds for `patterns/` too, whose
  interface is as small as it can be.
- It re-exports nothing and the package's modules are imported by name
  (`from bwtidy.queue.review import ReviewQueue`). This holds for `items/` and
  `queue/` and for `api/` and `gateway/`.
- `sections/` lies in between. Its `__init__.py` defines `Section`,
  `SECTIONS` and `SectionChange` and re-exports what reads and writes the
  notes JSON as a whole. Its section modules are imported by name.

No module imports a name that starts with an underscore from another module.
`backend/tests/repo/test_package_surfaces.py` checks all of this.

## One place for each thing

Some work has exactly one place in the code, so a rule about it holds
everywhere. A change that needs this work calls that place and never does it
again elsewhere:

- `bw/process.py` `run_cli`, the one way to run a bw CLI command
- `bw/revision.py` `same_revision`, the one comparison of two revisionDates
- `bw/cli_state.py`, the one read of bw's CLI state file
- `items/coordinates.py` `is_secret`, which decides what is secret
- `writes/path.py` `WritePath.apply`, the one write path to the vault
- `writes/note.py` `_write_note`, the one write of the tool note's notes
- `passphrase.py`, the only caller of scrypt
- `validation.py`, the one text of a validation error
- `protocol.py`, the strings the gateway, the worker and the frontend agree on
- `db.py` `Database`, the SQLite file at its one schema

`version.py` uses the stdlib only so that `scripts/devlib/versions.py` can
load it by path.
