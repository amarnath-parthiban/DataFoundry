# 07. AI engineering standards

Two uses of AI are covered: models inside the product, and agents that help write it. What exists is described in [AI_ENGINEERING.md](../AI_ENGINEERING.md) and [ADR 0014](../adr/0014-shared-ai-package.md) and is **Documented** or **Verified** here; standards marked "Proposed" are **Recommended**.

## Philosophy

**A model may suggest words and drafts. Code decides, and a person approves.** The project already works this way, and it is one of the best things about it. This document states the rule precisely enough to apply to new features.

### Classification

| Class | Example | Allowed? | Condition |
|---|---|---|---|
| **Interpretation**: free text to a typed draft | `intent compile --request` | Yes | The draft goes through the same validation as a person's, and always needs an Approval |
| **Explanation**: Evidence to prose | `analyze --narrate`, `autopsy narrate` | Yes | Every number and name must be in the Evidence; otherwise it is discarded |
| **Recommendation**: which option to choose | Ranking Suspects by model | Not now | Tried as an idea and rejected (ticket 220). Would need to beat the deterministic ranking on real cases |
| **Generation**: data or code that is used | Synthetic rows, SQL to run | No | Statistics and compilers do this better and can be checked |
| **Classification**: a label that changes a result | Relationship or not | No | The logistic model is explainable, calibrated and fast |

Test for a new feature: **remove the model; does the feature still give a correct, if plainer, result?** If not, redesign it. This restates rule 11.

## Provider abstraction

- **Today (Verified):** `packages/ai` holds one adapter for Ollama over the standard library, with no proxy, plus shared checks. The class is named `OllamaNarrator` although Intent Compiler uses it too.
- **Standard:** modules depend on a small port, `complete(prompt, schema) -> answer with metadata`. Rename the class when the file is next changed.
- **Do not add a second provider for its own sake.** A hosted model would send source structure off the machine, which contradicts the product's promise. If it is ever wanted, it needs an ADR, a per-source permission and a visible mark on every result.

## Model management

| Standard | State |
|---|---|
| Models are pinned by digest and refused when it differs | Verified |
| Temperature 0, seed 0, thinking off | Verified |
| A change of model or digest needs an evaluation on development cases, then one holdout run at the release | Documented |
| The digest, prompt version, options and Ollama version are stored with every call | Digest and prompt version stored; **Proposed:** add the Ollama version, since answers differ between sessions |
| One model per task, chosen by a published comparison | Documented |

**Determinism.** Temperature 0 and a fixed seed do not make answers repeatable across Ollama sessions (Documented). Therefore an evaluation of a model runs three times and reports the spread, and a stored answer is a record and never something to compute again.

## Prompts

- A prompt is a versioned file. A change of wording raises the version. (Exists.)
- A prompt says what the model is given, what it may answer and how to refuse.
- **Proposed:** a prompt is never improved by looking at holdout cases. The commit that raises the version names the development miss class it aims at.
- **Proposed:** set a token budget per prompt and fail the build of a prompt that exceeds it. Intent Compiler's prompt is about 2,100 tokens for a small schema; a hundred tables will not fit. Choose tables by code, from the graph, before asking.
- Source names in a prompt are data. Mark their beginning and end, and state that text inside is not an instruction.

## Structured outputs

- The answer is held to a JSON schema by the runtime and then validated again by Pydantic. (Exists.) The first prevents most errors; only the second is trusted.
- The schema lists only what the source has: table and column names as closed lists. (Exists for Intents.)
- Refusal is a normal, typed answer with a class, not an exception.
- Limits on length, depth and list size are part of the schema.

## Validation

In this order, stopping at the first failure:

1. Size, then parse, then schema.
2. Names exist in the Evidence or the catalog.
3. Numbers are in the Evidence, with the rounding rules already written for narration.
4. Domain rules: Intent Compiler's five passes with rule codes.
5. A person's Approval, bound to a hash, before anything runs.

A failure is stored with its class and without the text, since the text can repeat a value (existing practice).

## Retry and fallback

- **No retry within a call.** This is an existing decision and it stands. A silent retry hides an error rate and spends the person's time.
- **Proposed, measured first:** one visible repair turn for an Intent that fails with a rule code, sending only the code and the field. Three of the four outcome misses on the 0.2.0 development cases were invalid Intents, so there is something to gain. Adopt it only if development results improve without more false compiles, and report first-try and repaired results apart.
- **Fallback is never another model.** It is the deterministic path: templates instead of a narration, the form instead of a request.
- Time limit per call: 120 s by default today. When Ollama does not answer, say so in one line and carry on.

## Evaluation

[08](08_EVALUATION_TESTING_AND_QUALITY.md) is canonical for statistics. In addition, for a model feature:

- A versioned case file with an expected outcome, including requests that must be refused.
- A ceiling run with no model, which shows that the cases can be solved. (Exists for Intents.)
- A simple baseline: a template for prose, text-to-SQL for Intents. (Both exist.)
- Results split into useful, refused, invalid and **wrong but accepted**. The last is the number that matters most and should lead the report.
- Development cases that shaped a prompt never support a claim about new requests.

## Provenance

Store with every call: task, model, digest, prompt version, schema version, options, input hash, output hash, duration, token counts, outcome and failure class, trace identifier. Store the accepted output with the record it belongs to. Show "written by a model" beside every such text. Most of this exists as `ModelInvocation`; hashes and the Ollama version are proposed.

## Security

| Threat | Control |
|---|---|
| Text in a table or column name acts as an instruction | Closed name lists, delimiters, and no power to act. The worst result is a refused or odd draft |
| The model writes SQL | It is never run. The lifting experiment (MD-04) parses it and compiles new SQL |
| A changed local model | Digest check |
| Markup in an answer | Shown as text, never as HTML |
| Requests leave the machine | Fixed loopback address, no proxy |

## Privacy

A prompt may hold table and column names, Keys, Relationships, counts and Findings' messages. It may not hold rows, sample values, minimum or maximum, or credentials. **Proposed:** a test for each prompt that builds it from a source with marked values and asserts that none appear.

Text a person types as a request is stored with the Intent. The page should say so.

## Resource limits

- One model call at a time; no parallel calls.
- 512 output tokens by default, more only where a task needs it.
- Unload or reuse is left to Ollama. DataFoundry shows when it is waiting for a model to load.
- Data Mirage at a large scale and a local model compete for memory. Do not run both; `status` should show that a model is loaded.

## Agents that write this repository

### What works today (Verified)

`CLAUDE.md` with binding rules, two focused subagents, hooks that refuse unsafe commands and block a pull request with failing checks, tickets with a Resolution before work begins, and squash merges only.

### Workflow standard

1. **One goal per session**, stated with what must not change.
2. **Read before design:** the ticket's Resolution, the module's `api.py`, its tests.
3. **Test first for a rule or a scorer.** A change to a scorer names the measure it should move and by how much, before it is written.
4. **Small pull requests.** Over about 400 changed lines, split, unless generated.
5. **Two passes on review:** correctness against the ticket, then `security-reviewer` when a new input, output or stored value appears.
6. **A person merges.** Always.

### What an agent may do

| Action | Agent alone | With the maintainer's word |
|---|---|---|
| Read code, run static checks and default tests | Yes | |
| Create a branch, commit, open a pull request | When asked | |
| Create and drop scratch databases | | Yes |
| Apply a migration to a real database | | Yes, each time |
| Download data or add a dependency | | Yes |
| Open a holdout, change a bar, a case file or ground truth | | Yes, in writing |
| Merge, tag, publish, delete branches | | Yes |

### Context and memory

- **`CLAUDE.md` holds rules, not history.** The version on `main` moved the status text to `docs/STATUS.md`, which was right. That file is now two very long paragraphs; turn it into one short table per module that links to reports.
- **One source for each fact.** Numbers live in report files. Prose links to them rather than repeating them. Repeated numbers are how `ARCHITECTURE.md` went stale (F-23).
- **Working notes** at the repository root (the untracked `PROJECT_*.md` and `decision-questions*.md` files) should be promoted into tickets or removed by the maintainer. An agent reading them cannot tell which are current.
- **Personal memory** of a tool holds preferences and pointers. It never holds numbers or decisions that a second person would need.

### Instruction-file standards

Write each rule once, in one file, as a testable sentence with its reason when that is not obvious. Name exact commands. Delete a rule when a hook or test enforces it. Keep the file short enough to be read in full: a provisional limit of 150 lines.

**Recommended edits, not made in this audit:** in `CLAUDE.md`, list the eventual role of `packages/contracts` and replace the target package list that was never built; in the subagent for security, add the subprocess environment (F-16) and prompt contents to its checklist; in `docs/DEFINITION_OF_DONE.md`, add the items in [11](11_ENGINEERING_WORKFLOW_AND_DEFINITION_OF_DONE.md).

## Definition of done for an AI feature

1. Its class in the table above is stated, and it is an allowed one.
2. With Ollama stopped, the feature degrades as documented, and a test proves it.
3. The output has a schema, and every failure has a class.
4. Prompt, model and digest are versioned and stored with each call.
5. A test shows that no row value enters the prompt.
6. A case file exists with refusals, a ceiling and a baseline.
7. Three runs are reported with their spread, and wrong-but-accepted results come first.
8. The page and the report mark the text as model-written.
9. `docs/THREAT_MODEL.md` and `docs/AI_ENGINEERING.md` are updated.
