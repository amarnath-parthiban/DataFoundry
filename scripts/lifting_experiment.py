"""Roadmap item S3.2: the same model answering in Intent Compiler's own form and in SQL that is
lifted into it, on the development cases, runs taken in turn. The holdout is never opened here.

    uv run python scripts/lifting_experiment.py <out> --sqlite northwind.db [--runs 3]
        [--forms intent sql-output]

Needs Ollama with the pinned model. Writes one evaluation per run and form, and `lifting.json`
that names each SQL answer and why it was not lifted (null when it was). `outputs.json` holds
each case whose files and pages differ from its reference's: the scores compare rows only.
See docs/AI_ENGINEERING.md."""

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from ai import ModelReply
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


class OutputSqlPrompt(RefusingSqlPrompt):
    """The same, with a field for the file or page a Request asks for: a SELECT cannot say it."""

    def __init__(self, asked: str, source: SourceInfo) -> None:
        super().__init__(asked, source)
        self.system += (
            ' Beside "sql", give "output": "csv" or "parquet" when the Request asks for a file,'
            ' "page" when it asks for a page or report, and "rows" otherwise. Asking for a file or'
            ' a page is not a reason to refuse. "title" names the file\'s folder, in letters,'
            ' digits and underscores, or is the title of the page; leave it empty for "rows".'
        )

    def schema(self) -> dict[str, Any]:
        schema = super().schema()
        sql = schema["anyOf"][0]
        sql["properties"]["output"] = {"enum": ["rows", "csv", "parquet", "page"]}
        sql["properties"]["title"] = {"type": "string", "maxLength": 100}
        sql["required"] = ["answer", "sql", "output", "title"]
        return schema


FORMS: dict[str, Any] = {
    "intent": None,
    "sql": SqlPrompt,
    "sql-refusing": RefusingSqlPrompt,
    "sql-output": OutputSqlPrompt,
}


def outputs(document: dict[str, Any] | None) -> list[str]:
    """The files and pages an Intent makes, as `csv`, `parquet` or `page`."""
    steps = [s for s in (document or {}).get("steps", []) if s["op"] in ("export", "report")]
    return sorted("page" if s["op"] == "report" else s.get("format", "csv") for s in steps)


class Watched:
    """A model that also remembers which files and pages each Intent it gave would make."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.made = inner, dict[str, list[str]]()
        self.model, self.digest = inner.model, inner.digest
        self.temperature = inner.temperature

    def answer(self, prompt: Any) -> ModelReply:
        reply: ModelReply = self.inner.answer(prompt)
        if isinstance(prompt, request.RequestPrompt):
            try:
                self.made[prompt.request] = outputs(json.loads(reply.text or "{}").get("intent"))
            except (ValueError, AttributeError, KeyError, TypeError):
                self.made[prompt.request] = []
        return reply


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--sqlite", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--forms", nargs="+", choices=FORMS, default=list(FORMS))
    args = parser.parse_args()
    ids = {case.request: case.id for case in load_cases("development").cases}
    wanted = {c.id: outputs(c.reference) for c in load_cases("development").cases}
    lifting: dict[str, dict[str, str | None]] = {}
    differ: dict[str, dict[str, Any]] = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        for number in range(args.runs):
            for form in args.forms:
                prompt = FORMS[form]
                model: Any = intent_model("qwen3:8b", 60.0)
                if prompt is not None:
                    model = LiftingModel(model, prompt)
                watched = Watched(model)
                found = intent.evaluate_front_end(
                    f"sqlite:///{args.sqlite.resolve().as_posix()}",
                    None,
                    Path(scratch) / f"{form}-{number}",
                    watched,
                    case_set="development",
                    schema="main",
                    code_commit=code_commit(),
                )
                name = f"{form}-{number}"
                intent.write_evaluation(found, args.out / name)
                if prompt is not None:
                    lifting[name] = {ids[q]: why for q, why in model.answers.items() if q in ids}
                differ[name] = {
                    r.id: {"asked": wanted[r.id], "made": watched.made[q]}
                    for r in found.results
                    for q, i in ids.items()
                    if i == r.id and r.answer == "plan" and wanted[i] != watched.made[q]
                }
                answers = list(lifting.get(name, {}).values())
                false_compiles = found.miss_counts.get("false_compile", 0)
                print(
                    f"{name}: outcome {found.outcome_accuracy:.3f}, execution"
                    f" {found.execution_match:.3f}, false compiles {false_compiles},"
                    f" misses {found.miss_counts}, lifted {answers.count(None)}/{len(answers)},"
                    f" other outputs {differ[name]}",
                    flush=True,
                )
    for file, content in (("lifting", lifting), ("outputs", differ)):
        (args.out / f"{file}.json").write_text(json.dumps(content, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
