# Where state lives

This page lists every place that holds state and the one writer of each kind
of data. A new kind of state goes where its life fits, and a new writer of
existing data is a change of the architecture
([Layers and their rules](layers.md#changing-the-architecture)).

## The places

The picture shows the places of the container and your server with the
process that writes each.

```graphviz alt="The gateway writes the routing cookies and the running workers in its RAM, the usage stats file stats.db and, in the account directory, the directory itself with .pending and worker.log. The worker writes the session's keys and the vault in its RAM, app/bwtidy.sqlite and the files app/mcp-token.sha256, app/bw-login-state and app/delete-requested as well as the backups. bw, which the worker runs, writes the CLI state bw/ and the vault items and the tool note on your server."
digraph {
  rankdir=LR
  nodesep=0.15
  ranksep=0.5
  fontname="sans-serif"
  node [fontname="sans-serif" fontsize=13 shape=box style="rounded,filled" fillcolor="#ffffff" color="#5c6bc0" margin="0.12,0.06"]
  edge [fontname="sans-serif" fontsize=12 color="#455a64"]
  gateway [label="Gateway\nas root" fillcolor="#e8eaf6"]
  worker [label="Worker as the\naccount's uid" fillcolor="#e8eaf6"]
  bw [label="bw as the\naccount's uid" fillcolor="#e8eaf6"]
  node [fillcolor="#f1f8e9" color="#558b2f"]
  routes [label="Gateway RAM:\nrouting cookies,\nrunning workers"]
  stats [label="stats.db, with\nBWTIDY_STATS=1" shape=cylinder]
  ram [label="Worker RAM:\nthe session's keys,\nthe vault and more"]
  backups [label="Backups\n*.zip.age" shape=cylinder]
  subgraph cluster_account {
    label="/data/accounts/HOST/EMAIL/" labelloc=b labeljust=r style="rounded" color="#558b2f" fontcolor="#33691e"
    made [label="The directory,\n.pending, worker.log"]
    sqlite [label="app/bwtidy.sqlite" shape=cylinder]
    files [label="app/mcp-token.sha256\napp/bw-login-state\napp/delete-requested"]
    cli [label="bw/, the\nCLI state"]
  }
  vault [label="Your server:\nthe vault items\nand the tool note" fillcolor="#e8eaf6" color="#5c6bc0"]
  gateway -> routes
  gateway -> stats
  gateway -> made [label=" makes"]
  worker -> ram [minlen=2]
  worker -> sqlite
  worker -> files
  worker -> backups [minlen=2]
  worker -> bw [label=" runs"]
  bw -> cli
  bw -> vault
}
```

- Worker RAM goes with the session. It holds the master password with its
  hash, the session key and the server's Vaultwarden version (`session.py`)
  as well as the vault and the chain of own writes (`vault/`). It also holds
  the hidden identity and the last decrypted backup. When each UI entry was
  queued is kept there too along with the format results and the pattern
  counters.
- Gateway RAM is forgotten at a restart, and the browser logs in again.
- `stats.db` (`stats/db.py`) lies next to the accounts directory unless
  `BWTIDY_STATS_DB` names another place. It survives restarts and updates
  through its migrations.
- SQLite in `app/bwtidy.sqlite` (`db.py`) survives a restart and a deploy.
  Its schema has one version in `PRAGMA user_version`, and a worker refuses
  to start on a file of any other version and leaves it unchanged. At a
  worker's start the queue fails what a killed commit left approved and
  deletes the hidden values of failed entries (`queue/entries.py`). Pending
  UI entries are due at the next unlock.
- The tool note travels with the vault. Its notes JSON holds the sections
  `templates` and `datatypes` as well as `generator` and `toFill` (one module
  each in `sections/`). It holds no password.
- The account directory `/data/accounts/HOST/EMAIL/`
  ([Files and volumes](../reference/configuration.md#files-and-volumes)) is
  made at the account's first vault login. It also holds `home/`. The sockets
  lie in the account's socket directory under `/data/accounts/.run/`, which
  the gateway empties at its start.
- The backups `*.zip.age` live under the backups root in
  `/backups/HOST/EMAIL/` with `compose.yaml`. Otherwise they live in
  `app/backups/` of the account directory, or where `BWTIDY_BACKUPS_DIR`
  points.
- The browser holds state of four kinds:
    - React Query holds the server's data and two entries of the page's own.
      These are the account (`api/account.ts`) and the note above the
      unlock form (`shared/session.ts`).
    - The context of `commit/autoCommit.ts` holds the settling entries and
      the failures as well as the conflict marks.
    - localStorage holds per account the form's last server and email
      (`session/account.ts`), the account in use (`api/account.ts`) and the
      last log out (`shared/account.ts`). It also holds the queue entries
      seen (`commit/unread.ts`) and the failed entries reported
      (`commit/autoCommit.ts`). Per browser it holds the layout
      (`theme/layout.tsx`).
    - The cookies are `bwtidy_consent` and the color mode
      (`theme/colorMode.tsx`) as well as `bwtidy_account` of the gateway
      and `bwtidy_session` of the worker. The tabs of a profile share them,
      so a tab reloads when another changes the account or logs out.
      `GatewaySettings` reads `BWTIDY_COOKIE_NOTICE` and the account API
      exposes it to the frontend. The browser's account resolution waits
      for consent before it writes to localStorage or opens an account.
      See [Cookie notice](../reference/configuration.md#cookie-notice).

    Drafts and typed secrets stay in their component.

## Who writes each kind of data

Each kind of data has one writer. Where another module writes it too, the
table says why.

| Data | Writer | Module | Exception, and why |
| --- | --- | --- | --- |
| Vault items | `WritePath.apply` under its lock, each kind through its function in `APPLY` | `writes/path.py`, `writes/items.py`, `writes/create.py`, `writes/attachments.py`, `writes/restore.py` | `ensure_tool_note` (`vault/tool_note.py`) creates the tool note at the unlock. No session exists yet then and the write path needs the session's backup |
| Folders | the folder writes under the same lock | `writes/folders.py` | None |
| The tool note's notes JSON | `_write_note`, for a section save and for the entries of a converted item | `writes/note.py` | `new_tool_note` (`vault/tool_note.py`) gives a new note its first notes at the unlock |
| The tool note's fields: the removal of an earlier version's plain password fields, the push out of their history entries and the re-prompt | `remove_plain_passwords`, `clear_plain_history` and `turn_on_reprompt` from the unlock in `session.py` | `vault/tool_note.py` | The whole kind is outside the write path. It runs at the unlock before the session starts, which the write path needs |
| SQLite schema | `create_schema`, for a new file only | `db.py` | None. Nothing changes the tables of an existing file |
| SQLite `change_log` | `Database.record`, from `WritePath.apply` only | `writes/path.py` | `wipe_account_data` (`queue/wipe.py`) clears it for the account data deletion |
| SQLite `queue` | The intake stores the rows with `enqueue` and `store_refused_secret` or with `store_ui` in one transaction. `decide` writes every status, and `decide_all` writes those of a batch in one transaction. `dismiss` and `forget_failed_values` delete failed rows and their hidden values | `queue/intake.py`, `queue/entries.py` | `retry` (`queue/commit.py`) puts failed rows back to pending with their operations refreshed in one transaction (`reset_queue_entries`). `wipe_account_data` deletes every row except the pending MCP proposals kept on Write first |
| `tool_note_id` in SQLite `settings` | `ToolNoteId` | `vault/tool_note.py` | None |
| `auto_commit_after_seconds`, `auto_commit_max_entries` in SQLite `settings` | `AutoCommit.configure` | `queue/autocommit.py` | None |
| `hidden_identity`, `hidden_identities_recovered`, `hidden_identity_kept` and `hidden_identity_rotated` in SQLite `settings` | `HiddenValues` | `vault/hidden.py` | None |
| `backup_generation`, `backup_generations` and `ask_previous_password` in SQLite `settings` | `BackupGenerations`, from the unlock and the backups | `backups/generations.py` | None |
| `mcp_token_last_used` in SQLite `settings` | `McpToken`, deleted with the token | `mcp/auth.py` | None |
| `date_format`, `hide_tool_note`, `rare_fields_max` in SQLite `settings` | `set_display` | `api/settings.py` | None |
| SQLite `backup_fingerprints` | `create_backup`, one row per backup | `backups/collect.py` | `BackupKeeper` (`backups/keeper.py`) forgets a row with its backup and `wipe_account_data` clears the table |
| Backups `*.zip.age` | `write_encrypted`, from `create_backup` as well as `reencrypt_all` (the migration at the unlock) and `reencrypt_one` (`BackupKeeper.reencrypt_old`) | `backups/crypto.py` | `BackupKeeper` deletes them for the retention (`prune` in `backups/files.py`), for Delete and for the account data deletion (`wipe_account_data` in `queue/wipe.py`) |
| `mcp-token.sha256` | `McpToken.create` and `remove` | `mcp/auth.py` | None |
| `bw-login-state` | `LoginStateFile.record`, through `BwLogin.note` | `login_state.py`, `bw/login.py` | None |
| The delete marker `app/delete-requested` | `write_delete_marker`, for Delete my account | `api/account.py` | At a worker's start `drop_stale_delete_marker` deletes one that an earlier worker left. The gateway acts on it when the worker exits (`Gateway.delete_on_request`) |
| The pending marker `.pending` | `Accounts.create` | `gateway/accounts.py` | `WorkerLifetime.unlocked` (`worker.py`) deletes it after the first unlock, which only the worker sees |
| The account directories | `Accounts.create` (under a temporary name that it renames into place last) as well as `Accounts.delete` and `sweep_pending` | `gateway/accounts.py` | None |
| An account's directory under the backups root | `BackupsRoot.make` and `remove` | `gateway/backups.py` | None |
| `stats.db`, the usage stats | `Recorder.write` in batches from what `StatsMiddleware` notes and from the samples of `Recorder.capacity`, both through `stats/db.py` | `stats/recorder.py`, `gateway/stats.py` | `open_stats` (`stats/db.py`) runs the migrations at the gateway's start and `roll_up` runs the retention |
| `worker.log` | `Accounts.create` makes it and `open_log` opens it for the worker without following a link or blocking | `gateway/accounts.py`, `gateway/workers.py` | None |
| The CLI state `bw/` of an account | bw itself, run by `BwLogin` and `BwServeProcess` as well as `run_cli` | `bw/` | None |
| The vault in RAM | `VaultCache.load` | `vault/cache.py` | `replace_item` puts a tool note just written in at once (from `WritePath` and the unlock's writes of `vault/tool_note.py`), so a save reads as saved before the next load |
| The chain of own writes | `OwnWrites`, recorded by the write path's PUTs | `vault/own_writes.py` | None |
