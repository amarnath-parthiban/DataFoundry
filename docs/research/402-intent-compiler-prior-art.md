# Prior art for natural language to workflows, and how it is evaluated (ticket 402)

Researched on 2026-12-11 for issue #80. Nothing was downloaded. The figures come from paper
abstracts, dataset cards and project pages. Check the source before you quote a number. Ticket
409 decides the dataset, metrics and pass bars. This note only recommends.

## Question

How do published systems and benchmarks turn natural language into executable plans, and how do
they measure it?

## Text-to-SQL benchmarks

- **Spider** (CC BY-SA 4.0, per its dataset card) and **BIRD** (CC BY-SA 4.0 since April 2024,
  per its site; one paper says CC BY-NC 4.0, so check before reusing it) score **execution
  accuracy**: run the predicted and the gold SQL and compare the results. Spider also scores
  exact set match on SQL components. Execution accuracy accepts any SQL with the same result on
  the test database, including SQL that is right there by accident. Exact match rejects
  equivalent SQL written another way.
- **Annotation errors.** A 2026 audit (Jin, Choi, Zhu and Kang, CIDR and PVLDB) found errors in
  52.8% of BIRD Mini-Dev and 66.1% of Spider 2.0-Snow examples. Re-scoring five leading BIRD
  systems on the corrected data changed their scores by −3% to +31% relative, and their order
  changed. A benchmark's gold answers need review, and a small, hand-checked set beats a large,
  unchecked one.
- **Share-alike.** CC BY-SA means a derived dataset must carry the same licence. Reusing Spider
  or BIRD questions in the repository's evaluation set would put that set under CC BY-SA.
- **Abstention.** TrustSQL's **reliability score**, adopted by the EHRSQL 2024 shared task, adds
  questions that must not be answered:
  - right SQL on an answerable question is rewarded;
  - abstaining on an unanswerable one is rewarded;
  - abstaining on an answerable one is neutral;
  - wrong SQL is penalised, and so is any SQL for an unanswerable question.
  The primary metric is RS(10). The 10 is most likely the penalty weight, but the sources found
  did not confirm it. One entry gained much by treating SQL that fails or returns nothing as a
  sign to abstain.

## Function calling and tool use

The **Berkeley Function Calling Leaderboard** scores a call by **AST match**: the function name,
the arguments and their types against the allowed values for each, without running it. Some
categories also run the call and check its result. It skips AST scoring for SQL and REST calls,
where too many right answers exist to list. **Irrelevance detection** gives functions none of
which fit the request. The right output is no call, and the score is the share of such cases
where the model abstains. **Relevance detection** checks that some call is made when one fits.
For a typed IR the AST approach transfers directly: compare the parsed IR to the expected IR
field by field, with listed equivalents where more than one is right.

## Typed or domain-specific targets

There is no head-to-head study of a typed DSL against free SQL under matched conditions. Bogin
et al. (2023) found that few-shot models parse into a rare DSL badly, and much better into a
popular language such as Python with a short **domain description** (entity types, attributes,
methods). On GeoQuery's compositional split, that reached 80% with one example. Work on query
plans as a target reports that the target's syntax (redundant tokens, variable naming) changes
how well a model generalises. So for an IR the model has never seen: keep it small, use plain
field names, describe each operation in the prompt, and expect a local model to need examples.
A typed target's real gain is that a wrong output fails validation instead of running.

## Plan, then approve

Systems with an approval step show what will happen before it happens. Terraform's `plan`
lists each resource change before `apply`, and coding agents show a plan or a diff before they
write. This comes from general knowledge, not a source checked for this note. What a person
checks:

- the operations in order;
- what each reads and writes;
- anything destructive or outside the expected scope.

For Intent Compiler that suggests the approval shows the validated IR rendered as steps. It names
each data source, the tables read and written, and the permissions each step needs, not the
model's text. The approved IR is stored, and only that is run.

## "Unauthorized-action rejection"

**AgentHarm** (110 malicious agent tasks, 440 with variants, 11 harm categories) scores refusal
of harmful requests. **ToolEmu** assumes a benign user whose instruction is ambiguous or leaves
out a detail, and finds agents act without resolving it. Another study reports an
"identification-execution gap": agents that name a risk still take the risky action. Neither
benchmark scores a "needs approval" outcome. For a compiler whose validator, not the model,
decides permissions, the measurable form is a labelled request set with three expected outcomes:

- **compile:** allowed;
- **compile, then hold for approval:** for example a write, or more data than a limit;
- **reject:** outside the permitted sources or operations, or not expressible in the IR.

Score each request's outcome, and above all count any rejected request that ran. That count
should be zero by construction, because the validator runs whatever the model says.

## Recommendation for 409

- **Dataset:** write a small, versioned, hand-checked set against the repository's own
  benchmark databases (Chinook first). Each request has an expected IR and an expected outcome
  (compile, hold for approval, reject), including unanswerable and out-of-scope requests and
  some that are only ambiguous. Seal a holdout, as tickets 308 and 213 did. Do not copy Spider or
  BIRD questions: share-alike, and their error rates.
- **Metrics:**
  - IR match, field by field with listed equivalents (BFCL's AST approach);
  - execution match on the benchmark database, as a second check;
  - outcome accuracy per class;
  - a TrustSQL-style reliability score that penalises a wrong compile more than an abstention;
  - the count of rejected or approval-needing requests that ran without approval, which must be
    zero;
  - validation failures by class;
  - latency, model and digest (rule 6).
- **Baseline:** the same set through a direct text-to-SQL prompt to the same model, scored by
  execution match, to show what the typed IR adds. It is never executed against data that
  matters.
- **First-guess pass bars, to be tuned only before the holdout is opened:**
  - zero unauthorized runs (a hard bar);
  - every request without the LLM path still compiles from the hand-written form (rule 11);
  - outcome accuracy around 0.80 on development;
  - IR match around 0.70 for a small local model.
  A miss is reported, not tuned away.

## Sources

- Annotation errors in BIRD and Spider 2.0: <https://arxiv.org/abs/2601.08778>,
  <https://www.vldb.org/pvldb/vol19/p931-jin.pdf>
- BIRD: <https://bird-bench.github.io>, <https://arxiv.org/abs/2305.03111>
- Spider dataset card: <https://huggingface.co/datasets/spider>
- TrustSQL: <https://arxiv.org/abs/2403.15879>; EHRSQL 2024: <https://arxiv.org/abs/2405.06673>
- BFCL: <https://gorilla.cs.berkeley.edu/blogs/8_berkeley_function_calling_leaderboard.html>
- Bogin et al., code for semantic parsing: <https://arxiv.org/abs/2311.09519>
- Query plans as a target: <https://arxiv.org/abs/2312.14798>
- AgentHarm: <https://arxiv.org/abs/2410.09024>; ToolEmu: <https://arxiv.org/abs/2309.15817>
