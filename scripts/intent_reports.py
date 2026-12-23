"""Intent Compiler's release reports (docs/RELEASE.md): ticket 409's evaluation and the demo.

    uv run python scripts/intent_reports.py reports/intent/v<version> [--sqlite northwind.db]

Northwind comes from the PostgreSQL server at DATAFOUNDRY_BENCHMARK_DATABASE_URL, or from a
SQLite copy of it (tables in `main`) with --sqlite. Needs the pinned model in a local Ollama
(OLLAMA_HOST, or Ollama's default); no app database. Writes into <out>, which must not exist:

    development/   intent_evaluation.json and .html: the 40 development cases through the model,
                   beside the reference ceiling and the text-to-SQL baseline, pass bar version 1
    holdout/       the same for the 15 sealed holdout cases, run once per release (ticket 409)
    demo/          ticket 410's worked example: plan/, report/ and, from the model, request-plan/
"""

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Literal

from demo_intent import demo

from datafoundry_cli.code_commit import code_commit
from intent_compiler import api as intent
from schema_archaeologist import api as sa

MODEL = "qwen3:8b"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="A new directory for the reports.")
    parser.add_argument("--sqlite", type=Path, help="A SQLite copy of Northwind.")
    args = parser.parse_args()
    out: Path = args.out
    if out.exists():
        print(f"{out} already exists; release reports are never overwritten.", file=sys.stderr)
        return 2
    if args.sqlite is not None:
        url, password, schema = f"sqlite:///{args.sqlite.resolve().as_posix()}", None, "main"
    else:
        server = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
        if not server:
            print("Set DATAFOUNDRY_BENCHMARK_DATABASE_URL, or give --sqlite.", file=sys.stderr)
            return 2
        prepared = sa.prepare_postgres(sa.load_benchmark("northwind"), server)
        url, password, schema = prepared.source.url, prepared.password, "public"

    host = os.environ.get("OLLAMA_HOST")
    model = intent.request_model(
        MODEL, url=host if not host or host.startswith("http") else f"http://{host}"
    )
    with tempfile.TemporaryDirectory(prefix="datafoundry-intent-release-") as scratch:
        # The demo first and the holdout last, so nothing failing later wastes its one run.
        example = Path(scratch) / "demo"
        example.mkdir()
        if demo(url, password, example, schema) != 0:
            return 1
        for part in ("plan", "report", "request-plan"):  # no request-plan if the model refused
            if (example / part).exists():
                shutil.copytree(example / part, out / "demo" / part)
        _strip_local_paths(out / "demo")

        commit = code_commit()
        splits: tuple[Literal["development", "holdout"], ...] = ("development", "holdout")
        for split in splits:
            try:
                evaluation = intent.evaluate_front_end(
                    url,
                    password,
                    Path(scratch) / split,
                    model,
                    case_set=split,
                    schema=schema,
                    code_commit=commit,
                )
            except intent.ModelUnavailableError as error:
                print(f"Ollama is not reachable or not usable: {error}", file=sys.stderr)
                return 1
            # Written whatever it says: the holdout's one run is published as it is.
            intent.write_evaluation(evaluation, out / split)
            ceiling = sum(result.passed for result in evaluation.ceiling)
            print(f"{split}  {ceiling} of {len(evaluation.ceiling)} references pass the ceiling")
            for bar in evaluation.bars:
                state = "pass" if bar.passed else "MISS"
                print(f"{split}  {state}  {bar.name}: {bar.value} (bar {bar.target})")
    return 0


def _strip_local_paths(directory: Path) -> None:
    """The reports are published, so this machine's paths (and the user name in them) are not."""
    root = Path(__file__).resolve().parent.parent
    places = {str(root): ".", tempfile.gettempdir(): "%TEMP%", str(Path.home()): "~"}
    pages = [path for path in directory.rglob("*") if path.is_file()]
    for path in pages:
        text = path.read_text(encoding="utf-8")
        for local, shown in places.items():
            for form in (local, local.replace("\\", "\\\\"), Path(local).as_posix()):
                text = text.replace(form, shown)
        path.write_text(text, encoding="utf-8", newline="\n")
    name = Path.home().name
    leaked = [path.name for path in pages if name in path.read_text("utf-8")]
    if leaked:
        raise SystemExit(f"a local path is left in {leaked}")


if __name__ == "__main__":
    sys.exit(main())
