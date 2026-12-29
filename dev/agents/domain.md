# Domain docs

How the engineering skills read this repo's domain documentation when they
explore the code. bwtidy is a single context.

## Before exploring, read these

- **`GLOSSARY.md`** at the repo root
- **[docs/architecture.md](../../docs/architecture.md)** and its page of the
  area you are about to work in
- **`dev/adr/`**: the ADRs that touch that area

The ADRs live in `dev/adr/`, off the docs site. Every skill that would write
to `docs/adr/` (such as `/domain-modeling`) writes to `dev/adr/` instead. The
folder holds an empty `.keep` until its first ADR, which deletes it.

If `GLOSSARY.md` or an ADR does not exist, **proceed silently**. Don't
flag its absence and don't suggest creating it upfront. The `/domain-modeling`
skill (reached through `/grill-with-docs` and
`/improve-codebase-architecture`) creates them when terms or decisions get
resolved.

## File structure

```text
/
├── GLOSSARY.md
├── dev/
│   └── adr/
│       ├── 0001-event-sourced-orders.md
│       └── 0002-postgres-for-write-model.md
├── docs/
│   ├── architecture/
│   └── architecture.md
└── backend/ and frontend/
```

## The architecture pages and the ADRs

The two hold the same decisions for different readers:

- **The architecture pages** (`docs/architecture.md` and
  `docs/architecture/`) explain the whole architecture as it is, first and
  foremost to a human developer. An agent reads the parts that cover its
  work.
- **The ADRs** keep their original intent. Each is short and records one
  decision as it was made, with its reason and, when worth remembering, the
  options turned down. Use the format of the `/domain-modeling` skill
  (`ADR-FORMAT.md`).

The ADRs in `dev/adr/` taken together never contradict the architecture
pages. So one commit changes both:

- A new ADR that changes the architecture updates the architecture pages (and
  the contract, see AGENTS.md, Rules) in the same commit.
- A change to the architecture pages that overturns an ADR replaces it in the
  same commit. The new ADR names the old approach under Considered Options
  ("we did this, and dropped it, because...") and the old ADR is deleted. Git
  keeps it.
- An ADR on a decision the pages do not cover needs no change to them.

Both change only when the maintainers decide. An agent drafts an ADR or a
change to the pages as a proposal and leaves the decision to them. When your
output contradicts an ADR or the architecture, say so explicitly rather than
override it silently:

> _Contradicts ADR-0007 (event-sourced orders), but worth reopening because…_

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor
proposal, a hypothesis or a test name), use the term as `GLOSSARY.md` defines
it. Don't drift to synonyms the glossary avoids.

If the concept you need is not in the glossary yet, that is a signal. Either
you are inventing language the project does not use (reconsider) or there is
a real gap (note it for `/domain-modeling`).
