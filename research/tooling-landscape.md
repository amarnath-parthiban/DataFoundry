# Tooling landscape check (ticket 002)

Researched 2026-11-28. All facts below were read from the cited primary sources on that date. Where a primary source did not settle a point, it is marked **not verified**.

## 1. uv vs Poetry for a multi-package Python monorepo

**Answer: uv.** It has first-class workspaces with one shared lockfile; Poetry has no native workspace feature.

uv
- Workspaces: a `tool.uv.workspace` table with `members`; the workspace shares a single lockfile; members depend on each other via `workspace = true` in `tool.uv.sources` (installed editable); `uv run/sync --package <member>` targets one member. Source: https://docs.astral.sh/uv/concepts/projects/workspaces/
- Caveats (same page): one `requires-python` for the whole workspace (the intersection of members'); poor fit for members with conflicting dependencies; no import isolation (a member can import deps declared by another member).
- Lockfile: `uv.lock` is universal/cross-platform, human-readable TOML, uv-specific. The docs make no format-stability guarantee. Source: https://docs.astral.sh/uv/concepts/projects/layout/#the-lockfile
- Maturity/maintenance: very active; 0.13.10 published 2026-11-24 (still a 0.x version, so no 1.0 stability promise). Source: https://github.com/astral-sh/uv/releases

Poetry
- Actively maintained; 2.5.2 published 2026-11-21 (2.5.0 added Python 3.15 support). Requires Python 3.10+. Sources: https://github.com/python-poetry/poetry/releases , https://python-poetry.org/docs/
- No native workspaces found. The long-running "Monorepo / Monobuild support?" issue is closed (https://github.com/python-poetry/poetry/issues/936). The docs home page does not mention workspaces or monorepos. Search results showed the gap being filled by third-party plugins (e.g. poetry-monoranger-plugin: https://pypi.org/project/poetry-monoranger-plugin/0.4.0/). Plain Poetry means a lock file per package (secondary source; **not verified** against current Poetry docs).

CI speed: **not verified.** I found no first-party benchmark. uv's claimed speed advantage is plausible but unmeasured here.

## 2. SDV license and portfolio use

**Answer: Business Source License 1.1 (not open source); fine for a public portfolio repo, but not permissive.**

- Licensor DataCebo, Inc.; Additional Use Grant allows use of the work and derivatives provided you do not use them for a "Synthetic Data Service" (a commercial offering letting third parties use SDV's data specification, transformation, ML or synthetic-data features). Each version converts to MIT four years after its release. The license says it "is not an Open Source license." Public redistribution is allowed if the license is conspicuously displayed. Violation terminates rights. Source: https://raw.githubusercontent.com/sdv-dev/SDV/main/LICENSE
- A local, non-commercial portfolio platform that does not offer synthetic data to third parties as a service is within the grant. If DataFoundry were hosted as a public/commercial service exposing generation, it would not be.
- Active: v2.2.0 released 2026-11-06 (2.1.0 dropped Python 3.9). Source: https://github.com/sdv-dev/SDV/releases
- Related: CTGAN (same org) reports license NOASSERTION/"Other" via the GitHub API, so check its LICENSE file before depending on it directly. Source: https://api.github.com/repos/sdv-dev/CTGAN
- Permissive alternatives (license verified only where stated; capability fit not evaluated):
  - synthcity, Apache-2.0, last push 2026-04-21, tabular focus (no relational/multi-table claim in its description). https://api.github.com/repos/vanderschaarlab/synthcity
  - Rule-based generators such as Faker or Mimesis are the usual MIT-licensed fallback; **license not re-verified in this pass.**
  - Own implementation: a DataFoundry FK-aware sampler for the baseline, with SDV as an optional, separately installed comparison.

## 3. Schemathesis and OpenLineage Python client

**Schemathesis: actively maintained, production/stable, MIT, but moves fast.**
- Latest 4.34.4 (2026-11-27); five releases in the week 2026-11-22 to 11-27. PyPI: MIT, classifier "5 - Production/Stable", requires Python >=3.11. Sources: https://github.com/schemathesis/schemathesis/releases , https://pypi.org/pypi/schemathesis/json
- API stability: minor releases still change behaviour. 4.34.0 (2026-11-22) changed NDJSON report phases, made `call_and_validate()`/`validate_response()` failures `AssertionError`s, and altered path-parameter encoding (breaking-change reading is my inference; the notes do not label them breaking). 4.34.3 changed fuzzing to generate fields independently. Source: releases page above.
- **Not verified:** exact date and contents of the 4.0.0 major release (changelog URLs I tried returned 404). No 5.x exists in the releases read.

**OpenLineage Python client (`openlineage-python`): actively maintained, Apache-2.0, 1.x.**
- Latest 1.55.0 (2026-10-30); roughly monthly minor releases (1.51 to 1.55 between 2026-07-09 and 2026-10-30). Requires Python >=3.10, supports 3.14. License Apache-2.0. Sources: https://github.com/OpenLineage/OpenLineage/releases , https://pypi.org/pypi/openlineage-python/json
- API: core classes `RunEvent`, `RunState`, `Run`, `Job`, `Dataset`, `Transport` (https://openlineage.io/docs/client/python). The docs state no versioning or compatibility policy. Minors have changed transports and validation: 1.53.0 switched `AsyncHttpTransport` from httpx to httpx2, and generated models now enforce `dependentRequired`, which may reject previously accepted events. The spec is versioned separately from the client.

## 4. Local Ollama models and structured output

**Answer: Ollama's structured output (`format` = JSON schema) is a documented, non-experimental feature, but not free of bugs; model choice matters, and no first-party reliability benchmark exists.**

Feature status
- Documented as a standard capability, not labeled experimental/beta; pass a JSON schema (or Pydantic `model_json_schema()`) in `format`; also available via the OpenAI-compatible `response_format`. Tips from the docs: put the schema in the prompt too, use temperature 0. Ollama cloud does not support it. Source: https://docs.ollama.com/capabilities/structured-outputs
- Introduced 2024-12-06; the post lists "performance and accuracy improvements" and GPU-accelerated sampling as future work. Source: https://ollama.com/blog/structured-outputs
- Open issues on 2026-11-28 (a GitHub search for structured output/format/schema returned 32 open) include: json_schema requests failing on a 0.40.18 Windows/ROCm regression (https://github.com/ollama/ollama/issues/19918); long grammar-constrained generation crashing on CUDA 13 (https://github.com/ollama/ollama/issues/17026); schema ignored for cloud models (https://github.com/ollama/ollama/issues/12362); tool calls fail when `format` is set (https://github.com/ollama/ollama/issues/18944); Gemma4 schema not enforced when `think:true` answers without reasoning (https://github.com/ollama/ollama/issues/18774).
- Ollama is at 0.40.x (pre-1.0) with releases every few days (https://github.com/ollama/ollama/releases): pin the version.

Models (fit for 16-32 GB RAM; download sizes from library pages are a rough proxy for RAM at default quantization)
- `qwen3` family: 8b 5.2 GB, 14b 9.3 GB, 30b 19 GB, 32b 20 GB; tools + thinking tags. https://ollama.com/library/qwen3
- `qwen3.8:27b`: 18 GB, 256K context, text+image, thinking on by default (can be disabled per request); newer and popular (7.7M pulls). https://ollama.com/library/qwen3.8
- Other recent small/medium models on the tools-capable list: nemotron-3.5-lightning (30B MoE, 3B active), mimo-v2.6 (9B), lfm3 (1.7B). https://ollama.com/search?c=tools
- **Not verified:** which model is "most reliable" at JSON-schema output. No primary benchmark found. The `format` mechanism constrains output to the schema, but the bugs above show enforcement can fail, and semantic quality still varies by model. Practical guidance from the primary sources: temperature 0, schema in the prompt, disable thinking for extraction calls (Gemma4 issue), and validate with Pydantic on return. Choose the default by running DataFoundry's own schemas against 2-3 candidates (e.g. qwen3:8b/14b, qwen3.8:27b on 32 GB).
- Model licenses: not stated on the Ollama library pages fetched; check each model's upstream license before documenting.

## Implications for DataFoundry

1. Replace "Poetry" in CLAUDE.md's planned tooling with uv workspaces (single `uv.lock`, one member per module). Record as an ADR. Accept the single `requires-python` constraint; pin one version (>=3.11 so Schemathesis works).
2. Treat SDV as an optional, separately installed baseline, not a core dependency. State BSL 1.1 in the README and never expose generation as a hosted service. Keep a permissive path (own FK-aware sampler, synthcity for tabular) so the platform and its tests do not depend on a non-OSI license.
3. Pin Schemathesis (minors change reports and behaviour) and wrap it inside ContractBreaker; consume results through a DataFoundry-owned schema, not its NDJSON report format directly.
4. Pin `openlineage-python` and emit events through a thin adapter; add a contract test against a recorded event fixture, since generated models can start rejecting events.
5. Ollama structured output is usable but buggy at the edges: pin Ollama, always Pydantic-validate responses, disable thinking for schema calls, and keep the "works without an LLM" rule (CLAUDE.md principle 11). Run a small in-repo model bake-off before choosing defaults.
6. Not done here: CI speed measurement of uv vs Poetry; Schemathesis 4.0 changelog; license check of Faker/Mimesis and of chosen Ollama models.
