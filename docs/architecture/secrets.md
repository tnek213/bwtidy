# Where the secret rules are enforced

A secret value never reaches logs, SQLite, test output, error messages or MCP
responses. Each rule is kept in a few named places rather than by every
caller, so a new route, tool or log line goes through one of them.

[Secret values and backups](../explanation/secrets.md) states the rules.
These places keep them:

- `items/coordinates.py` `is_secret` decides what is secret, and every check
  below asks it.
- `api/grid.py` masks secret cells. Its `secret` route is the only one that
  answers a secret.
- `mcp/vault.py` gives the agent column names and projections without secret
  values. It never hands over an item of the cache and leaves the tool note
  out. `mcp/server.py` answers only while a session is unlocked and MCP is on,
  and it reports an error by its type only.
- `queue/intake.py` refuses an agent's secret and stores a silent refusal
  without its value. A silent refusal answers the agent exactly as an
  accepted proposal does, so no answer, error or timing confirms a guessed
  secret. It encrypts every queued secret through `vault/hidden.py`. It
  encrypts the summary of every agent proposal too, as it may hold a guess.
  `queue/agent.py` reports a failure to the agent as one fixed word.
- `vault/hidden.py` keeps the identity for queued secrets in SQLite only
  encrypted with the master password. The identity is in RAM only while the
  session runs.
- `db.py` deletes a hidden value (a dismissed or old failed entry, or one
  gone after a restart) with `secure_delete`, so its ciphertext does not
  linger in freed pages.
- `queue/view.py` masks secrets in every diff.
- `writes/rules.py` keeps a secret out of plain columns. It checks in
  `validate` in batch order and on a new item, and at write time on the item
  each write GETs.
- `writes/path.py` passes on only the text of `BwError` and `ValueError`.
- `db.py` keeps kinds, ids and coordinates in the change log but never values
  or error messages.
- `stats/parse.py` keeps of a request only the names that the worker gives
  (`stats/report.py`). It never keeps a path or an id and never an argument
  or a message.
- `validation.py` never quotes a refused value in a validation error in
  either app. `logs.py` keeps other libraries at WARNING.
- `api/datatypes.py` reads the body of its two check routes by hand, as a
  value being checked can be a secret that FastAPI's own 422 would echo.
- `vault/formats.py` keeps the format results in memory only, by item id and
  column and never by a hash of a value. `vault/statistics.py` keeps lengths
  and counts only, and no MCP tool reads either.
- The frontend keeps a typed secret in the state of its dialog, never in a
  React Query key or in storage. That holds for New item and for the values
  a datatype check sends.
- `bw/login.py` masks the password and the session key in the CLI's output.
  The CLI's output and what the user types into it are never logged.
- Logs and backup errors name an attachment by its id and never by its file
  name.
- `api/generator.py` answers an example of the generator to the dialog only
  and never stores or logs it.
- `backups/collect.py` passes `BW_SESSION` in the environment, and no export
  touches the disk in plain.
- `backups/keeper.py` holds the session's master password and key for the
  background backup only while it runs. `backups/generations.py` tells the
  backups of each master password apart by random ids, never by anything
  derived from a password.
- Tests compare a secret with the value they expect and assert only the bool
  (`secret_is` in `tests/e2e/support/api.py`).
