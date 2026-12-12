# Assurance case

This page argues why bwtidy keeps the promises it makes about your vault. It
names what bwtidy protects and from whom. It draws the boundaries where trust
changes and shows how secure design principles and the defenses against common
weaknesses apply. The details live on the pages it links to.

## What bwtidy promises

These are the security requirements of bwtidy:

- A secret value stays in your vault and in encrypted files. You see one only
  when you reveal it ([Secret values and backups](secrets.md)).
- Your master password stays in the worker's memory and never reaches the disk
  ([What the master password does](login.md#what-the-master-password-does)).
- One account cannot read another account's files or reach its unlocked vault
  ([How accounts are kept apart](isolation.md)).
- An agent never sees a secret value and never writes a change you did not
  approve ([What an agent can do](mcp.md)).
- Every write of your changes has a backup of the whole vault from right
  before it ([Backups](secrets.md#backups)).
- bwtidy never deletes an item but moves it to the trash
  ([Trash, never delete](edits.md#trash-never-delete)).

bwtidy does not protect against these:

- Anyone who is root on the host or can run Docker there. They can read every
  file and every worker's memory
  ([What root can still see](isolation.md#what-root-can-still-see)).
- A flaw in the Bitwarden CLI or in your server. Those are for Bitwarden or
  the server's makers to fix ([The Bitwarden CLI](bw-cli.md)).
- A browser or an MCP client that is itself compromised. It acts with your
  session or your token.

## The threat model

bwtidy protects the unlocked vault and the master password. It also protects
the secret values, the backups and the MCP token. These are the ones who may
go after them:

- Someone who reaches the page. Anyone who does can try a login, so
  [Run bwtidy](../how-to/run.md#behind-a-reverse-proxy) has you keep it inside
  your own network. Wrong passwords slow down the next tries
  ([The session](login.md#the-session)) and the number of workers is capped.
- A web page in your browser. It may send requests to bwtidy or point a host
  name of its own at it. The cookies are SameSite Strict and the MCP server
  answers only the host names you allowed.
- An AI agent connected through MCP. Text in your vault may mislead it, so it
  gets no secret value and can only propose changes.
- Another account on the same bwtidy. Each account runs as its own Linux user
  and owns its files alone.
- Data that bwtidy reads but did not write. That covers the vault's contents,
  the patterns of a datatype and a backup that is being restored.
- A dependency or a build step that was tampered with. The lock files and the
  pinned images limit what a build takes in, and each image carries signed
  provenance.

## Trust boundaries

Trust changes where data crosses from one box to the next in the picture.
Everything that crosses a boundary is checked on the side that receives it.

```mermaid alt="The browser and the MCP client sit outside bwtidy and send untrusted requests to the gateway, which runs as root and holds no vault. The gateway passes each request to the worker of one account, which runs as that account's uid and checks the session or the token again. The worker talks to its own bw serve over a socket only its uid can open, and the Bitwarden CLI talks to your server over HTTPS. The worker keeps its files and backups in directories only its uid can open. An agent's proposal reaches the vault only after you approve it."
%%{init: {"htmlLabels": false, "flowchart": {"htmlLabels": false, "rankSpacing": 32, "nodeSpacing": 24}}}%%
flowchart LR
  browser["Browser"]
  agent["MCP client"]
  subgraph container["bwtidy container"]
    gateway["Gateway as root<br/>holds no vault"]
    subgraph account["One account's uid"]
      worker["Worker"]
      serve["bw serve"]
      files[("Account files<br/>and backups")]
    end
  end
  server["Your server"]
  browser -- "HTTP" --> gateway
  agent -- "HTTP with token" --> gateway
  gateway -- "socket" --> worker
  worker -- "socket" --> serve
  worker --> files
  serve -- "HTTPS" --> server
```

- The browser and the MCP client to the gateway. Every request is untrusted.
  The routing cookie only picks a worker and authorizes nothing
  ([The gateway and workers](../architecture/gateway.md)).
- The gateway to a worker. The gateway runs as root but holds no vault. The
  worker checks the session cookie or the MCP token again. The gateway reads
  only three small files of an account and only when the account's uid owns
  them.
- A worker to its `bw serve`. `bw serve` has no authentication of its own, so
  it listens only on a socket in a directory that only the account's uid can
  open.
- The Bitwarden CLI to your server. The server must be an `https` URL that
  resolves to a public address or one that `BWTIDY_ALLOWED_SERVERS` names. With
  [Reach only your vault](../how-to/run.md#reach-only-your-vault) the
  container reaches nothing else.
- A worker to its files. The account's directory and backups have mode 0700.
  The SQLite file holds secret values only age-encrypted and a backup is
  encrypted with your master password.
- An agent's proposal to your vault. A proposal waits on the Queue page until
  you approve it ([You approve every change](mcp.md#you-approve-every-change)).

## Secure design principles

bwtidy applies the design principles of Saltzer and Schroeder like this:

- Economy of mechanism. One write path writes every change to the vault and
  one function decides what is secret
  ([Enforcing the secret rules](../architecture/secrets.md)). Edits from the
  grid and from an agent go through the same queue.
- Fail-safe defaults. Every login starts with MCP switched off. The web port
  is published only on the host's 127.0.0.1 and a refused backup stops the
  write it was for.
- Complete mediation. The worker checks every request itself and does not
  rely on the gateway. The rules of a write are checked again when the item
  is written ([How a write flows](../architecture/write-flow.md)).
- Open design. The source and these pages are public. The protection rests
  on age and on your vault's own encryption rather than on keeping a design
  secret.
- Separation of privilege. An agent proposes and only you approve. A new
  login during a session needs that session's master password.
- Least privilege. Each worker runs as its account's uid with no other
  groups. The container has a read-only root file system and only the
  capabilities the gateway needs ([The container](../architecture/container.md)).
- Least common mechanism. Each account has its own worker and its own
  `bw serve`. The gateway and the workers share no state in memory.
- Psychological acceptability. A secret cell shows with one click and hides
  again by itself. Backups need no step of yours, and every change shows as a
  diff on the Queue page before it is written.

The image holds only what runs, as every package in it is code an attacker
could use. Every input from outside is checked against what is allowed and
refused otherwise.

## Common weaknesses

The list below takes the common weaknesses of the CWE Top 25 that apply to a
web app like bwtidy and says how each is countered:

- Injection (CWE-78 and CWE-89). The Bitwarden CLI is started with a list of
  arguments and never through a shell. SQL statements take their values as
  parameters.
- Cross-site scripting (CWE-79). React escapes every value it shows, and the
  frontend never sets raw HTML.
- Cross-site request forgery (CWE-352). The cookies are HttpOnly and SameSite
  Strict. The MCP server takes a bearer token and checks the Host header.
- Path traversal (CWE-22). The gateway never follows a symlink into an
  account's directory. The restore script keeps every attachment inside its
  restore directory.
- Missing authentication or authorization (CWE-306 and CWE-862). Only the
  session cookie or the MCP token opens an account. bwtidy keeps only a hash
  of the token and compares secrets in constant time.
- Brute force (CWE-307). Wrong master passwords make the next tries wait
  longer, and the starts of workers are capped.
- Sensitive data in logs and errors (CWE-532 and CWE-209). A secret value
  never reaches a log, an error message or an MCP answer. A validation error
  never quotes the refused value.
- Server-side request forgery (CWE-918). A server must resolve to a public
  address. bwtidy checks that when you name it and again right before the
  login.
- Hard-coded credentials (CWE-798). The code holds no credential. Secret
  scanning with push protection guards the repository.
- Unsafe deserialization (CWE-502). bwtidy reads JSON into typed models and
  never unpickles data.
- Vulnerable dependencies (CWE-1104). Dependabot and the image scans report a
  known flaw, and the lock files make an update a reviewed change.

These defenses are checked on every change. CodeQL and Ruff's security rules
look for common flaws and the tests compare a secret only as a yes or no.
`SECURITY.md` lists
[every automated check](https://github.com/tnek213/bwtidy/blob/main/SECURITY.md#automated-security-checks).

## For developers

The architecture names the places that keep the secret rules in
[Enforcing the secret rules](../architecture/secrets.md). A change that
crosses a boundary above keeps its check on the receiving side.
