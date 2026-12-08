# Logging in

Getting into your vault on a Bitwarden or Vaultwarden server takes up to
three steps. You pick the account, log the Bitwarden CLI in once and unlock
the vault. The steps to follow are in
[Run bwtidy](../how-to/run.md#log-in-the-first-time), and this page explains
what happens behind them.

Whether the vault login or the unlock comes next depends on whether the
account's CLI is logged in. The CLI stays logged in from one session to the
next, so most of the time you only unlock.

```mermaid alt="A browser without a remembered account starts at the account form. The account form and a remembered account both lead to the vault login while the CLI is logged out and to the unlock while it is logged in. Both start a session, and a failed unlock at the vault login leaves the unlock to try again. When the session ends the same choice comes again, and Switch account goes back to the account form."
stateDiagram-v2
  direction LR
  state "Account form" as Account
  state "Vault login" as BwLogin
  state "Unlock" as Unlock
  state "Session" as Session
  state cli <<choice>>
  [*] --> Account: no account remembered
  [*] --> cli: account remembered
  Account --> cli
  cli --> BwLogin: CLI logged out
  cli --> Unlock: CLI logged in
  BwLogin --> Session
  BwLogin --> Unlock: unlock fails
  Unlock --> Session
  Session --> cli: session ends
  Session --> Account: Switch account
```

## The account

An account is a server and an email. The server is the https address of a
host, with its port when that is not 443. It has no path. The account form
only picks the account. It starts nothing and asks for no password. The
browser remembers the account, so the next time you skip the form. A new
account gets its own directory at its first vault login and keeps it only
when that login and the first unlock succeed. bwtidy refuses a server that
does not resolve to a public address unless `BWTIDY_ALLOWED_SERVERS` allows
it (see [Configuration](../reference/configuration.md#set-in-env)).

All tabs of a browser profile work with the same account. When one tab
switches account or logs out, the other tabs reload.

## The Bitwarden CLI login

bwtidy runs the real `bw login` for you in a pseudo-terminal and shows its
output in the console under the form. The master password reaches the CLI
through its environment and never through its command line. Before the
console shows or keeps a line it replaces the password and the session key
with bullets.

The CLI may ask questions, which you answer in the field under the console.
On the first login from a new device bitwarden.com emails you a one-time
code. An account with two-step login asks for its code. Once the login is
done the CLI keeps it in the account's directory and from then on you only
unlock.

## The unlock

The unlock sends the master password to the account's `bw serve`, which
decrypts the vault. Then bwtidy syncs and loads the vault into the worker's
memory. It makes sure [its note](tool-note.md) is there and checks whether
your master password changed since the last login (see
[The backups after a master password change](#the-backups-after-a-master-password-change)).
The vault login unlocks with the password you typed for it, so you type it
only once.

## The session

A session is a cookie in this browser that lasts until the browser quits at
the latest. Only one runs per account. A new login replaces it but needs the
running session's master password. A wrong one changes nothing and the
running session goes on. After 3 wrong passwords in a row bwtidy refuses
every try for 1 second, even one with the right password. Each further wrong
password doubles that wait up to a minute. The count is per account because
the proxy hides the address. When your master password changes on the server
during a session, a login with the new one is refused until that session
ends.

Each open tab tells bwtidy every 30 seconds that it is still open. Activity
is any request a tab makes for you. The heartbeat and the requests a page
makes on a timer do not count.

The session ends when one of these happens:

- you log out or switch account
- 2 minutes pass after the last tab closed
- 2 hours pass without activity
- the container stops

Both times are defaults that
[Configuration](../reference/configuration.md#set-in-env) lets you change.
At the end bwtidy first tries to write your unsaved edits. An edit it cannot
write in time stays pending for the next unlock (see
[How edits are saved](edits.md#the-queue-and-the-auto-commit)). Then
`bw serve` is locked
and the password and the session key are wiped from memory. MCP is switched
off and the worker exits. The CLI stays logged in unless you tick "Also log
out of Bitwarden" in the Log out dialog.

When `bw serve` exits during a session, bwtidy starts it again and unlocks it
with the password in memory. So the session goes on. It ends only when that
unlock fails.

## What the master password is used for

bwtidy needs your master password for these things:

- It unlocks `bw serve` and logs the CLI in.
- It is the passphrase of every backup and of the key that encrypts your
  queued secret edits (see [Secret values and backups](secrets.md)).
- A slow hash of it stays in memory to check a new login against the running
  session.

The password stays in the worker's memory while the session runs. It never
goes to disk, not even in [the bwtidy note](tool-note.md). It never reaches
a log or the SQLite file. The browser's storage and agents never get it
either.

## The backups after a master password change

Every backup is encrypted with the master password you had when bwtidy wrote
it. bwtidy keeps no copy of your master password, so after you change it the
backups made before the change no longer open with the current one. These
are the old backups. bwtidy re-encrypts them with your current master
password only when you type an earlier one.

The first login after a change starts as usual and re-encrypts nothing. A
banner then says that your master password changed and asks for the previous
one. It offers three choices:

- Re-encrypt with the previous master password you type. bwtidy tries it on
  the most recent old backup first and goes back in time from there. It
  re-encrypts every old backup it opens and tells you how many are left.
- Later hides the banner. It comes back at the next login.
- Continue without it stops the banner for good, until your master password
  changes again. The old backups stay where they are. bwtidy cannot restore
  from them until you type an earlier master password at one of the yellow
  Restore buttons in the Change log. You can always restore from them by
  hand with the earlier master password (see [Restoring a
  backup](../restore.md)).

A backup that the password you type does not open stays old. It may need an
even earlier master password, which you can type at its yellow Restore. The
banner also stops once no old backup is left.

A wrong previous password counts like a wrong login password, with the same
wait. bwtidy re-encrypts one backup at a time and replaces each file whole.
A re-encryption cut short leaves every backup readable with the earlier or
the current password. Typing the earlier password again finishes it.

Secret edits you queued before the change wait for an earlier master
password too. Until you type one they fail when bwtidy writes them, with a
message that says so. The [Queue](../reference/ui.md#queue) page then shows a
yellow box with the button Earlier master password. It works even when no
old backup is left and the banner never showed, and also after Continue
without it. Once the password opens them you can retry the failed entries.

## For developers

The frontend decides whether you see a login page or the app. The gateway
starts a worker only for a login or an unlock. Before any worker runs the
gateway reads the CLI's last known login state from a file in the account's
directory, which each worker updates. The worker's session
manager holds the master password and the session key until the session
ends. The code behind this page is in
[The backend's tiers](../architecture/backend.md) of the
architecture.
