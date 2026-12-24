"""Roadmap item S3.2: the same model answering in Intent Compiler's own form and in SQL that is
lifted into it, on the development cases, runs taken in turn. The holdout is never opened here.

    uv run python scripts/lifting_experiment.py <out> --sqlite northwind.db [--runs 3]

Needs Ollama with the pinned model. Writes one evaluation per run and form, and `lifting.json`
that names each SQL answer and why it was not lifted (null when it was).
See docs/AI_ENGINEERING.md."""

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from datafoundry_cli.code_commit import code_commit
from datafoundry_cli.main import intent_model
from intent_compiler import api as intent
from intent_compiler.application import request
from intent_compiler.evaluation.baseline import SqlPrompt
from intent_compiler.evaluation.cases import load_cases
from intent_compiler.evaluation.lifting import LiftingModel
from intent_compiler.validation.catalog import SourceInfo

_START, _END = "First decide whether to refuse. Refuse when:", "Otherwise answer with an Intent."


class RefusingSqlPrompt(SqlPrompt):
    """The baseline's prompt with the front end's own rules for when to refuse."""

    def __init__(self, asked: str, source: SourceInfo) -> None:
        super().__init__(asked, source)
        rules = request.RequestPrompt(asked, source).system
        rules = rules[rules.index(_START) : rules.index(_END)]
        self.system += f"\n\n{rules}Otherwise answer with SQL."


FORMS: dict[str, Any] = {"intent": None, "sql": SqlPrompt, "sql-refusing": RefusingSqlPrompt}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--sqlite", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    ids = {case.request: case.id for case in load_cases("development").cases}
    lifting: dict[str, dict[str, str | None]] = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        for number in range(args.runs):
            for form, prompt in FORMS.items():
                model: Any = intent_model("qwen3:8b", 60.0)
                if prompt is not None:
                    model = LiftingModel(model, prompt)
                found = intent.evaluate_front_end(
                    f"sqlite:///{args.sqlite.resolve().as_posix()}",
                    None,
                    Path(scratch) / f"{form}-{number}",
                    model,
                    case_set="development",
                    schema="main",
                    code_commit=code_commit(),
                )
                name = f"{form}-{number}"
                intent.write_evaluation(found, args.out / name)
                if prompt is not None:
                    lifting[name] = {ids[q]: why for q, why in model.answers.items() if q in ids}
                answers = list(lifting.get(name, {}).values())
                false_compiles = found.miss_counts.get("false_compile", 0)
                print(
                    f"{name}: outcome {found.outcome_accuracy:.3f}, execution"
                    f" {found.execution_match:.3f}, false compiles {false_compiles},"
                    f" misses {found.miss_counts}, lifted {answers.count(None)}/{len(answers)}",
                    flush=True,
                )
    (args.out / "lifting.json").write_text(json.dumps(lifting, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
