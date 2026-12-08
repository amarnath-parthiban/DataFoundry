---
id: "305"
title: Reusing Hypothesis and Schemathesis
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "300"
blocked_by: ["301", "303"]
---

## Question

How much of the testing engine is wrapped, and where is the seam? CLAUDE.md and rule 12 say ContractBreaker wraps Hypothesis and Schemathesis and builds no fuzzing engine. Decide:

- Which dependencies are added (Schemathesis, an HTTP client, a spec parser) and their pins; each needs the maintainer's OK before it is installed. Whether Schemathesis is a core dependency or an optional extra, as SDV is ([The SDV question](105-dm-sdv.md)).
- The adapter port that keeps them replaceable (rule 8), and what the domain layer sees (it must not import them).
- Which mutations and checks come from Schemathesis, which from Hypothesis strategies, and which are DataFoundry's own deterministic operators. Where the line is between configuring an engine and writing one.
- How a failure is minimized and replayed: Hypothesis shrinking, a stored request, a seed.
- How the run stays deterministic enough to evaluate (seeds, derandomized mode, a pinned version recorded with each run).

Needs the maintainer's decision: new dependencies and the core-or-extra choice.

## Maintainer's decisions (2026-12-06)

- **Schemathesis is a core dependency of ContractBreaker**, not an optional extra: it is MIT-licensed, unlike SDV, and the module is built on it. Its version is pinned and recorded with each run. It is added only when the module is built; any further dependency still needs the maintainer's OK.

## Resolution (2026-12-08)

The maintainer's decision of 2026-12-06 above stands (Schemathesis is a core, pinned dependency). The rest follows the research of ticket 301 (`docs/research/301-contractbreaker-tooling.md`), accepted on 2026-12-08:

- **The seam:** an application-layer port takes a spec location, a base URL, the allowed methods, a seed and budgets, and returns plain domain records, one per failure. The domain never imports Schemathesis or Hypothesis (rule 8).
- **The adapter** runs the pinned `st run` in a subprocess, with `--seed`, `--generation-deterministic`, `--workers 1`, `--generation-database none`, `--exclude-method` for POST, PUT, PATCH and DELETE unless the target is the shipped sample (ticket 310), `--rate-limit`, `--max-examples`, `--max-time`, and `--report json,har` into a temporary directory of its own. [ADR 0017](../docs/adr/0017-contractbreaker-runs-the-schemathesis-cli.md) records why the CLI and not the Python API.
- **Checks:** ticket 303's classes 1 to 5 come from Schemathesis's checks; class 6 is ContractBreaker's own, written as Schemathesis custom checks. Mutations and sequences are Schemathesis's; nothing of our own generates requests (rule 12).
- **Minimization and replay:** Schemathesis shrinks a failure; the lasting reproduction is the stored request or request sequence, not a seed or a Hypothesis blob, which do not survive an upgrade. `contract replay` sends it again.
- **Determinism:** the seed, deterministic generation, one worker, no example database, and the pinned version recorded with each run. Against a user's service, which may not answer the same way twice, the replay outcome marks a result flaky.
- **Dependencies:** Schemathesis only, installed when the module is built. Anything else needs the maintainer's OK.
