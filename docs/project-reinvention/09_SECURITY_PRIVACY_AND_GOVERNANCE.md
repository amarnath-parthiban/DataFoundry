# 09. Security, privacy and governance

[THREAT_MODEL.md](../THREAT_MODEL.md) is the project's canonical threat model and describes controls in detail. This document reviews it, ranks what remains and proposes changes. It is canonical for threats `T-01` to `T-16`. The column "Existing mitigation" is Documented in the threat model unless marked Verified; "Proposed mitigation" is Recommended and not built.

## Assessment

**No critical or high finding was made.** Controls were read in code and, for the page, seen working. This was a design review, not a penetration test.

Strong points (Verified): no write path to a source; an API on the loopback address only, with host, origin, peer and token checks and a strict content policy; no model-written SQL is run; an Approval is bound to a Plan's hash; append-only triggers; values kept out of logs and errors; dependencies and actions pinned.

The assumption that shapes everything: **one trusted person on one machine.** It is reasonable for this product. Any change to it, such as sharing the page on a network, invalidates much of the model and is out of scope (issue #81, MD-12).

## Threat model

Impact and residual risk are judged for that assumption.

| ID | Asset | Actor | Surface | Preconditions | Impact | Existing mitigation | Residual | Proposed mitigation | Validation test |
|---|---|---|---|---|---|---|---|---|---|
| T-01 | Source data | Faulty code or a careless role | Connection to a source | Role can write | High | Read-only session or attach for every kind; advice to use a reader role | Low; MySQL relies on DuckDB alone | Warn at `source add` when the role can write | Registering a writer role prints the warning; a write attempt fails on each kind |
| T-02 | Source credentials | Anyone reading state, logs or reports | Configuration, errors | | High | Passwords by variable name only; URLs with passwords refused; hidden parameters | Low | Keep | Search state, logs and reports for a marked password after a full run |
| T-03 | Source credentials | A process started by DataFoundry | Schemathesis inherits the environment (F-16) | A hook or dependency is hostile, or a report captures variables | High | None beyond pinned versions | **Medium** | Pass a short list of variables: path, home, locale, temporary folder, and the one credential chosen | A marked variable is absent from the subprocess |
| T-04 | Password and values on the network | A network attacker | MySQL without verified TLS (F-18) | Server on another machine | High | Documented; "use a local or trusted network" | **Medium for remote servers** | Refuse a non-loopback MySQL host unless the person passes an explicit flag that names the risk; verify certificates if the extension allows it | A remote host without the flag is refused |
| T-05 | Real values in state | Whoever gets the database or a backup | Minimum, maximum, up to 10 sample values (F-17) | Source has personal data | Medium | Never whole rows; documented | **Medium** | A `--no-values` option that stores none; a retention rule (MD-10) | A run with the option leaves no marked value in any table |
| T-06 | Values in the temporary copy | Local user, or a stolen disk | `datafoundry-probe-*` after a crash | Process killed | Medium | Deleted on normal exit; documented | Low to medium | On start, report and offer to remove old folders | Kill a run; the next start reports it |
| T-07 | Request contents | Reader of a report | ContractBreaker's bodies and, later, the journal | Specification examples hold real data | Medium | Credentials, cookies and response bodies removed; size caps | Low now, medium with a journal | Store the journal under the same caps; say in the report what it holds | A marked header, cookie and response never appear |
| T-08 | A person's service | ContractBreaker | `contract run` on localhost | Service with side effects on GET | Medium | Loopback only, explicit flag, safe methods, 1,000 requests, 300 s, 10 a second | Low | Never replay a history without a reset command from the person | Without a reset command no prefix replay is sent |
| T-09 | App state | Another local account or process | API on 127.0.0.1 | Shared machine | Medium | Loopback check, token, documented limit | Medium, accepted | Keep; say it when `serve` starts | Start message contains it |
| T-10 | App state | A web page open in the browser | Cross-site request, DNS rebinding | `serve` is running | Medium | Host list, origin check, token, JSON only, no-store | Low | Keep; cover every new endpoint with the same tests | Wrong host, origin or token is refused on every route |
| T-11 | The reader's browser | A crafted table or column name | Page and reports | Untrusted source | Medium | Text only, content policy with nonce, escaped JSON | Low | Extend the tests to new screens, the graph and copied commands | A name with markup shows as text; a name with shell characters is quoted in a copied command |
| T-12 | Results a person relies on | A crafted name acting on a model | Prompts | Model feature used | Medium | Closed name lists, checks, no power to act, Approval | Low | Delimiters; tests with instructions in names | A name holding an instruction changes no outcome beyond a refusal |
| T-13 | The machine's resources | A crafted file or huge source | DuckDB, parsers, regular expressions in specifications | Untrusted input | Medium | Memory, time and row limits; size caps | Low to medium: `analyze` has no overall time limit | An optional time limit and a clear cancel | A run stops at its limit and records it |
| T-14 | The code itself | A hijacked dependency | uv, npm, actions, DuckDB extensions | Compromised release | High | Lock files, pinned actions, week-old rule for npm, scripts ignored in CI | Medium: no scan for known vulnerabilities; extensions are fetched by DuckDB | Weekly audit of both lock files; list the extension versions in Settings | The weekly job fails on a planted vulnerable version |
| T-15 | People in the source data | A reader of a synthetic copy | Copies resemble real rows | Copy shared as "anonymous" | High | Privacy audit, warnings, no guarantee claimed | **Medium, inherent** | The report and manifest state "not anonymous"; keep the audit beside the copy | Every output format carries the statement |
| T-16 | Trust in results | The project itself | A misleading claim, a moved bar, a reused holdout | Pressure to look good | Medium | Bars first, misses published, holdouts sealed | Medium | Rules in [08](08_EVALUATION_TESTING_AND_QUALITY.md) | Release checklist, gate G9 and G10 |

## Trust boundaries

The diagram is in [05](05_TARGET_ARCHITECTURE_AND_INTEGRATION_CONTRACTS.md). In words:

- **Untrusted:** source contents and names, event files, specifications, service responses, model output, other web pages.
- **Trusted:** the person, their account, the app database, the shipped ground truth and model files.
- **Restricted:** DuckDB and Schemathesis, which run on untrusted input and should get as little as possible.

## Source permissions

- Today a registered source may be read by every command. A production flag that refuses all reads is decided as the first step, but not now ([ticket 413](../../.wayfinder/413-ic-source-permissions.md)). This audit agrees with the order.
- **Recommended when it is built:** the flag is set at registration, defaults to "not production", and is checked in one place, the `source_access` package, so that no module can forget it.
- Per-table limits should wait for a real need.

## Credentials

Keep the present design: names of variables, never values. Two additions: the short environment for subprocesses (T-03, S0.6), and a check in `status` that the variable is set, without showing it. Do not add a password store.

## API

Keep every control. For each new endpoint:

1. It is read-only, or it writes one append-only decision.
2. It is in the shared test that tries a wrong host, origin and token.
3. It returns no credential and no value beyond what the matching report shows.
4. Lists are paged.

Approving a Plan in the page would make a browser click the gate for running code on data. **Do not add it before** the threat model covers it and the Approval request carries the Plan's hash that was shown.

## SQL safety

- Names are quoted by one function per dialect and values are parameters or typed literals (Verified by reading; not proved).
- Model-written SQL never runs outside the evaluation, where ADR 0019 guards the baseline.
- The lifting experiment (MD-04) must hold the same line: parse, translate, discard the text, compile new SQL. Its test is that a statement outside the 13 operations is refused by type, not by searching the text.

## Approval model

| Action | Who approves | Bound to | State |
|---|---|---|---|
| Run a Plan that exports, or that a model drafted | The person | Hash of the Plan | Exists |
| Accept or reject a claim, Suspect or Violation | The person | Subject identifier | Exists |
| Write outside a new folder or file | Nobody; it is refused | | Exists |
| Send unsafe methods to a person's service | Not offered | | Keep (MD-12) |
| Apply a migration | The maintainer, each time | Revision | Practice |

Add the text or fields that were on screen to the hash (contract `C5`), so an Approval covers what was read.

## Subprocesses

One subprocess is used in production code: Schemathesis. Standard for it and any other: a fixed command as a list and no shell; a short environment; a working folder of its own; time and output limits; an exact version; reports parsed as untrusted input. The first two need work (F-16); the others exist.

## Model safety

See [07](07_AI_ENGINEERING_STANDARDS.md). In short: names only, no rows; checks before use; no power to act.

## Privacy of synthetic data

- **Say it plainly:** a synthetic copy is not anonymous. The audit estimates how often it repeats rare real values and how close its rows are to real ones. It does not prove safety.
- **Known limits:** small tables cannot be judged; labels of common values are real; the attack is one kind among many.
- **Pull request #224** worsens a privacy measure beyond the project's own bar on two of three seeds for AdventureWorks. Accepting that is MD-01 and must be explicit. This audit recommends against it while an alternative that changes no value is untested.
- **The `dp` generator** protects parts of each table only. Its name should not appear in general descriptions of the product.

## Logging

Current rules are right. Add three things: logs older than a chosen age are listed by `storage` and removed on request; new events carry counts and classes only; and driver messages, which the threat model admits can repeat a value, are cut to their class for source errors as DuckDB's already are.

## Artifacts

Reports are files that travel. Each should state, near the top, what real data it holds ("This report shows real minimum and maximum values"). Add an option to write a report without values, sharing the switch in T-05.

## Retention

Append-only state and a duty to delete are in conflict. This is MD-10.

| Option | For | Against |
|---|---|---|
| A. Keep everything; drop the database to forget | Simple; today's rule | Loses all other work |
| **B. Do not store values in the first place, as an option** | No conflict with immutability | Findings are harder to understand |
| C. Redact values, keep the claim and a record of the redaction | Precise | Needs an exception in the triggers, which weakens rule 10 |
| D. One schema per source, dropped whole | Clean boundary | Large migration |

**Recommendation: B now, and C only if a real need appears,** as an ADR.

## Supply chain

Exists: lock files, actions pinned by commit, monthly updates, a week's wait for npm, install scripts disabled in CI. Add: a weekly vulnerability audit of both lock files; a list of third-party licences, since SDV's licence already shaped a decision; and a monthly look at open update requests. Two have waited since 2026-12-06.

## Governance

- **Decisions:** tickets for questions, ADRs for choices that are hard to reverse, both already in use. An ADR's status is updated in the change that meets its condition (F-23).
- **Authority:** the maintainer alone decides the twelve items in [12](12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md).
- **Honesty:** a published claim carries its evidence label. The project does not describe itself as secure, private, anonymous or production-ready.

## Residual risks to accept knowingly

1. Any process under the person's account can read and post through the API (T-09).
2. DuckDB's and Python's parsers are trusted with untrusted files.
3. State, reports and logs are not encrypted; use full-disk encryption.
4. A synthetic copy can reveal something about someone (T-15).

## Acceptance criteria

1. The subprocess gets only listed variables, with a test (S0.6).
2. A remote MySQL host needs an explicit flag, with a test.
3. A run can be made that stores no real value, with a test over every table (S5.3).
4. Every API route is in the shared refusal test.
5. Both lock files are audited weekly.
6. `docs/THREAT_MODEL.md` has no statement that another part of it contradicts, and covers the journal before it is stored.
