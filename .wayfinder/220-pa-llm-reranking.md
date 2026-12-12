---
id: "220"
title: LLM re-ranking of Suspects (#85)
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: []
---

Status: decided 2026-12-06 (see Resolution). Drafted 2026-12-06 from issue #85.

## Question

Should an LLM re-rank an Investigation's Suspects, and what would show it is worth adopting?

## The problem

The LLM only narrates the top 3 Suspects; the deterministic ranker is the source of truth ([ticket 208](208-pa-llm-role.md), ADR 0009). The issue proposes letting the LLM re-rank over stored Evidence, validated like narration, adopted only if it beats the ranker on AC@k. Research ([ticket 202](202-pa-rca-prior-art.md)) found LLM agents fail on propagated failures, so the prior is against it.

## What exists now

- The ranker is hand-set and deterministic (algorithm version 2). Ticket 211 reports that the naive "earliest anomaly" baseline scored AC@1 1.00 on the original scenarios, so the ranker has little headroom on this benchmark. The current ranker's AC@1 and AC@3 on all 126 cases should be read from the latest `autopsy_evaluation.json`; this draft did not rerun the evaluation.
- Narration machinery exists and passes its bar: an Ollama adapter pinned by model digest (`infrastructure/ollama.py`), a structured prompt, validators for parse, citations, numbers and leading cause (`root_cause/narration.py`), immutable `narration` and `model_invocation` records, and a local evaluation on 126 benchmark cases plus a 126-case held-out set, with `qwen3:8b` scoring 126/126 on both ([ticket 213](213-pa-narration-holdout.md)).
- Re-ranking would need: a prompt over every Suspect's Evidence (not three), a new validator (a permutation of the given Suspect ids, no invented ones, no number changes), a separate record linked to the Investigation (rule 10), a separate command (rule 11), and an evaluation of AC@k for both rankings on the same cases (rule 6).
- Evaluation runs locally, not in CI (needs Ollama and a GPU, ticket 208). Any model pull is a download needing the maintainer's OK.

## Options

### A. A headroom check first, no LLM

Read the ranker's current AC@1 and AC@3, and list its misses by class from the evaluation. If AC@1 is above about 0.97 there is nothing for a re-ranker to win on this benchmark, and the adoption test (beat the ranker on AC@k) cannot be passed. Record that in this ticket and close the issue as "no headroom on the benchmark".
- Cost: under 1 hour. Risk: none.

### B. Experiment, not adoption

Build the re-ranker as an evaluation-only path (not a CLI feature): prompt, validator, AC@k for ranker, LLM and a hybrid (LLM only reorders ties or Suspects within 0.1 of each other), over the 126 cases and the held-out seeds. Report whether it helps, with failure classes.
- Cost: about 12-16 hours. Risk: low to medium. Probably a negative result, which is a fine finding if reported honestly.

### C. A harder benchmark tier, then B

Add scenarios where the ranker is imperfect (two simultaneous failures, an anomaly with no clear cause, noisy upstream states), then run B. This gives a re-ranker something to improve.
- Cost: about 30-40 hours. Risk: high. New scenarios change the manifest version, the pass bar and the narration evaluation, and it is easy to design scenarios the LLM is meant to win, which is a form of tuning to the test.

## Recommendation

A now, then B only if A finds misses worth the effort. C only if the maintainer wants the module to explore the LLM's value on cases hard for statistics. The brief's own claim is that the LLM is an investigator, not the source of truth, and ADR 0009 makes that structural: even a successful re-ranker would run as a separate, optional, validated result and never replace the stored ranking.

Portfolio value: high for B as a written negative or positive result with numbers (it shows evaluation discipline and takes a position backed by data), low for shipping the feature. It is also the cheapest decision to make and it informs #78: calibration needs wrong rankings to calibrate against.

## Questions for the maintainer

1. Run A first and close the issue if there is no headroom?
2. If B, is the success criterion "beat the ranker on AC@1 on the 126 cases and the held-out seeds", or "no worse and cheaper to extend"?
3. May a hybrid (LLM breaks near-ties only) count as adoption, or only a full re-rank?
4. Which models for B: only `qwen3:8b`, already pinned, or a second one (a download needing your OK)?
5. Is C worth the cost, given the risk of designing cases to suit the LLM?

## Resolution

Decided 2026-12-06: the maintainer accepted the Recommendation above as written.

- **Option A now:** the one-hour headroom check. Option B only if A finds misses worth the effort; option C not planned.
- Any re-ranker stays a separate, optional, validated result and never replaces the stored ranking (ADR 0009).
- Open before building B: questions 2-5.
- **Build order across tickets 214-220** (issues): #85, #84, #76, #82, #78, #75, #83.

- **Answered by the maintainer on 2026-12-11**, for B if A finds headroom: Q2, B is adopted only if it beats the ranker on AC@1 on the 126 cases and the held-out seeds. Q3, a hybrid (the LLM breaks near-ties only) counts, reported apart from a full re-rank. Q4, `qwen3:8b` only, already pinned. Q5, option C is not worth it: the risk is designing cases to suit the LLM. No question is open.

- **Option A run, 2026-12-11 (issue #85 closed):** `datafoundry autopsy eval` on main at 0fbaf76, 126 development cases (3 seeds, manifest version 2, algorithm version 2), 15 healthy controls: AC@1 1.00, AC@3 1.00, false-positive rate 0.00, no misses, median 0.003 s. Baselines: earliest anomaly AC@1 0.86, blame symptom 0.24, random 0.13. Class accuracy is 0.976 (node right, class wrong in 3 cases), which a re-ranker of nodes would not change. There is no headroom on this benchmark, so B is not built. #78 (ticket 216) waits on headroom too and stays blocked until the benchmark gains cases the ranker misses.
