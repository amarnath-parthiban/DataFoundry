"""`intent_evaluation.json` and its offline page, `intent_evaluation.html` (ticket 409)."""

from pathlib import Path

from intent_compiler.evaluation.front_end import FrontEndEvaluation
from intent_compiler.evaluation.reference import ReferenceEvaluation
from report_kit import environment

_environment = environment("intent_compiler", "evaluation/templates")


def write_evaluation(
    evaluation: ReferenceEvaluation | FrontEndEvaluation, directory: Path
) -> tuple[Path, Path]:
    """Both files in `directory`, which must not exist yet."""
    directory.mkdir(parents=True)
    json_path = directory / "intent_evaluation.json"
    json_path.write_text(
        evaluation.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    html_path = directory / "intent_evaluation.html"
    page = "intent_evaluation" if evaluation.kind == "reference" else "intent_front_end"
    html = _environment.get_template(f"{page}.html.j2").render(evaluation=evaluation)
    html_path.write_text(html, encoding="utf-8", newline="\n")
    return json_path, html_path
