# 11. Engineering workflow and definition of done

The current rules are in `CLAUDE.md`, [DEFINITION_OF_DONE.md](../DEFINITION_OF_DONE.md) and [RELEASE.md](../RELEASE.md). They are good, and this document keeps them. It adds what the audit found missing. Additions are **Recommended**; none has been applied.

## Engineering standards

| Topic | Standard | State |
|---|---|---|
| Structure | Domain, application, infrastructure; checked by import contracts | Exists |
| Types | `mypy` strict; frozen Pydantic models at every boundary | Exists |
| Size | Split a file when a change to it needs two unrelated parts read; look first at files over about 800 lines | Proposed; `main.py`, `generation.py` and the evaluation harness qualify |
| Errors | Catch the narrow class; record its class; never turn an error into "nothing found" | Proposed second half (F-11) |
| Limits | Every cap has a count on the run when it is reached | Proposed (F-11) |
| Shortcuts | `shortcut:` comment with the limit and when to upgrade | Exists, 20 in the code |
| Names | `GLOSSARY.md` first | Exists |
| Dependencies | A new one needs a reason, a licence check and the maintainer's word | Practice |
| TypeScript | Strict; API types generated from the API's schema | Second half proposed |

## Tests

- New logic has a test, and an invariant has a Hypothesis property (exists).
- A bug fix begins with a test that fails for the reported reason.
- A test never finds a file by counting parent folders. That pattern broke the mutation job (F-09).
- A test that asserts "nothing was found" also asserts that the search ran.
- Tests use no network and no real home folder.

## Branches and review

1. Branch from the current `origin/main`. The branch checked out during this audit was eight commits behind, which makes review and local tests misleading.
2. One purpose for each pull request, linked to an issue or ticket.
3. The description states: what changed, why, how it was checked, what was not checked, and the effect on measures if any.
4. Squash merge with the head commit matched (exists, enforced by a hook).
5. Delete the branch and its worktree after the merge. About 130 branches and 18 worktrees remain; the maintainer should clear them once, after checking each for unmerged work.
6. A draft older than two weeks gets a decision: finish, park with a reason, or close.

**Review questions, in order:** Is it the right problem? Does it do what the ticket says? What happens when it fails? What does a person see? Is anything now untrue in the documents?

## Work with AI agents

The permission table and session rules are in [07](07_AI_ENGINEERING_STANDARDS.md). In daily use:

- Give an agent the finding or item identifier, the files, what must not change, and how it will be checked.
- Ask for evidence, not assurance: the command and its output.
- An agent's measurement is repeated once by the maintainer before it is published.
- An agent never writes both a benchmark's answers and the code that is scored on them in one session.

## Breaking down work

- An item in [12](12_ROADMAP_DECISIONS_AND_RISK_REGISTER.md) is at most about 20 hours and ends in something that can be used or measured.
- Begin each with the cheapest step that could show it to be wrong. For the journal: replay one lost defect by hand. For order-aware links: one table in a notebook-sized script.
- A stage ends with a release or a written decision, so that stopping after any stage leaves the project whole.

## Knowledge files

| File | Holds | Rule |
|---|---|---|
| `CLAUDE.md` | Rules and commands | Under 150 lines; no history |
| `docs/STATUS.md` (main only) | What exists now | One short table for each module, linking to reports |
| `GLOSSARY.md` | Terms | One entry each |
| `.wayfinder/` | Questions and Resolutions | Closed tickets are not edited, only superseded |
| `docs/adr/` | Choices that are hard to reverse | Below |
| `reports/` | Published results | Never edited |
| `docs/project-reinvention/` | This audit | A dated proposal. Move accepted parts to tickets and ADRs, then stop updating it |

The last row matters: thirteen more documents would otherwise become a second source of truth.

## Architecture governance

**An ADR is needed when** a choice changes a module boundary, a stored format that others read, a trust boundary, a guarantee to the person, a core dependency, or reverses an earlier ADR.

- **States:** proposed, accepted, superseded, rejected. Each proposed ADR names the condition and date by which it will be decided.
- The change that meets the condition also updates the state. ADR 0018 shows what happens otherwise.
- An ADR that turns out to be wrong on a fact gets a dated correction. ADR 0017's statement about the seed needs one (F-30).

**ADRs this plan would need, if approved:** the undecided tier and `SchemaGraph`; the journal and replay from a clean start; an amendment to ADR 0018 for the lifting experiment's adoption; the outcome for ADR 0016; storing no values as an option.

## Documentation

- A document has one reader and one purpose, stated in its first lines.
- Numbers come from a report file and are linked.
- When code makes a sentence false, the same change corrects it (exists as item 9 of the definition of done).
- **Proposed check:** a small test that compares counts in `ARCHITECTURE.md` with the code: modules, tables, last migration.
- Long evaluation histories belong with the reports. Keep in `EVALUATION_STRATEGY.md` the method and the current result.

## Versions

**Problem (F-10).** Between releases the package still reports the released version, and every run stores it.

**Proposed rule (MD-02).** After a release, the version becomes the next one with a development mark, for example `0.3.0.dev0`. Every run and report also stores the commit and whether the tree had changes. Stored runs from before keep what they have; a report shows "commit not recorded".

- Each module keeps its own version and tag.
- A change of scoring model, prompt, generator or detector constants raises at least the minor version.
- Contract versions change only as [05](05_TARGET_ARCHITECTURE_AND_INTEGRATION_CONTRACTS.md) says.

## Releases

Keep the present steps. The order, with additions marked:

1. Freeze: only fixes after this point.
2. Development evaluation, three seeds. **New:** with intervals and decisions.
3. Security review of what changed since the last tag.
4. Holdout, opened once with the maintainer's word. **New:** logged.
5. Reports written and committed.
6. **New:** the release note begins with what does not work or was missed.
7. Version set, tag, Pages.
8. **New:** repeat one published number from a clean checkout.
9. **New:** next development version set in the same hour.

## Definition of done

The nine items of `docs/DEFINITION_OF_DONE.md` hold for everything. In addition:

### A feature

- [ ] Its result carries Evidence, its limits, and its code version and commit.
- [ ] Failure, empty and partial cases were each seen, not assumed.
- [ ] Caps and swallowed errors are counted.
- [ ] It works without Ollama, or says in one line that it needs it.
- [ ] A person can reach it from the CLI or page without copying an identifier by hand, or there is a reason.

### A module

- [ ] One sentence says who it is for, and one says what it cannot do.
- [ ] A demo needs no server and under a minute.
- [ ] Its results appear in the scorecard with an evidence label.
- [ ] Its executions appear in `ExecutionSummary`.
- [ ] Its threats are in the threat model.
- [ ] Its released contract versions have stored examples.

### An evaluation

The eight items in [08](08_EVALUATION_TESTING_AND_QUALITY.md).

### A release

- [ ] Gates G1 to G4, G9 and G10 hold; G5 to G7 once they exist.
- [ ] The weekly workflows are green, or the reason is in the release note.
- [ ] No document contradicts the release.
- [ ] Open decisions that affect the release are answered.
- [ ] Misses and undecided bars are stated first.

### An architectural change

- [ ] An ADR with alternatives and the reason to reverse it.
- [ ] Import contracts updated in the same change.
- [ ] Old records can still be read, by a test.
- [ ] The migration was run up and down on a scratch database.
- [ ] A way back that loses no data.

### A workflow that a person uses

- [ ] A decision and its Evidence are on one screen.
- [ ] Checked at 375, 768, 1,024 and 1,440 px, in light and dark, with the keyboard only.
- [ ] Loading, empty, error and partial states exist.
- [ ] What a step will write, and where, is shown before it.
- [ ] Someone who did not build it has completed it once.
