"""Writes the public site into `reports/`, and the scorecard into the README (ADR 0023).

    uv run datafoundry-site          write every generated file
    uv run datafoundry-site --check  write nothing; fail when a generated file is out of date

GitHub Pages serves `reports/` as it is, so the pages are committed. They link only to each other,
with relative paths, and hold no number that was typed here: figures come from `results.py` and
`demos.py`, which read the report files.
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

from jinja2 import Environment, StrictUndefined
from pydantic import ValidationError

from datafoundry_site import attempts, demos
from datafoundry_site.catalog import Candidate, Catalog, Module, Release, before, load
from datafoundry_site.results import ReportError, Result, read
from report_kit import environment, stylesheet

REPO = "https://github.com/amarnath-parthiban/DataFoundry"
STATIC = ("site.css", "site.js", "favicon.svg")
README_BLOCK = re.compile(r"(<!-- scorecard:start[^>]*-->\n).*?(<!-- scorecard:end -->)", re.S)


@dataclass(frozen=True)
class Entry:
    """One line of the scorecard: a release, a candidate that was not released, or a
    development run of `main` since the last release."""

    module: Module
    release: Release | None
    candidate: Candidate | None
    on: date
    summary: str
    results: tuple[Result, ...]

    @property
    def id(self) -> str:
        name = self.release.version.replace(".", "") if self.release else "main"
        if self.candidate:
            name = self.candidate.name.lower().replace(" ", "-")
        return f"{self.module.tag_prefix.removesuffix('-v')}-{name}"

    @property
    def label(self) -> str:
        if self.candidate:
            return f"{self.candidate.name}, not released"
        return self.release.version if self.release else "main, unreleased"

    @property
    def tag(self) -> str | None:
        return self.module.tag_prefix + self.release.version if self.release else None

    @property
    def date(self) -> str:
        return _day(self.on)

    @property
    def developments(self) -> tuple[Result, ...]:
        return tuple(r for r in self.results if r.evaluation.split == "development")

    @property
    def holdouts(self) -> tuple[Result, ...]:
        return tuple(r for r in self.results if r.evaluation.split == "holdout")

    @property
    def development(self) -> Result:
        return self.developments[0]

    @property
    def holdout(self) -> Result | None:
        return self.holdouts[0] if self.holdouts else None


def entries(catalog: Catalog, reports: Path) -> list[Entry]:
    """Every release and development run with its results, newest first."""
    found = []
    for release in catalog.releases:
        module = catalog.module(release.module)
        results = tuple(read(reports, e, release.version) for e in release.evaluations)
        for result in results:
            if not before(result.started, release):
                raise ReportError(f"{release.key}: an evaluation started after the release")
        entry = Entry(module, release, None, release.tagged.date(), release.summary, results)
        found.append((release.tagged, entry))
    for item in catalog.candidates:
        module = catalog.module(item.module)
        results = tuple(read(reports, evaluation) for evaluation in item.evaluations)
        entry = Entry(module, None, item, item.date, item.summary, results)
        found.append((results[-1].started, entry))
    for run in catalog.development_runs:
        module = catalog.module(run.module)
        result = read(reports, run.evaluation)
        entry = Entry(module, None, None, run.date, run.summary, (result,))
        found.append((result.started, entry))
    found.sort(key=lambda item: item[0], reverse=True)
    return [entry for _, entry in found]


def render(root: Path) -> dict[Path, str]:
    """Every generated file under `root`, by its path."""
    reports = root / "reports"
    catalog = load(reports)
    scored = entries(catalog, reports)
    latest = {
        module.id: next(e for e in scored if e.release and e.module == module)
        for module in catalog.modules
    }
    current = {e.module.id: e for e in scored if not (e.release or e.candidate)}
    shared: dict[str, Any] = {
        "catalog": catalog,
        "modules": catalog.modules,
        "entries": scored,
        "releases": [entry for entry in scored if entry.release],
        "latest": latest,
        "current": current,
    }
    jinja = _jinja()
    pages: dict[str, dict[str, Any]] = {
        "index.html": {"walk": demos.walkthrough(reports), "walk_path": demos.WALKTHROUGH},
        "scorecard.html": {"compare": [_plain(entry) for entry in scored]},
        "architecture.html": {},
        "did-not-work.html": _attempts(reports, scored),
        "start.html": {},
        "modules/schema-archaeologist.html": {"graph": demos.schema_graph(reports)},
        "modules/data-mirage.html": {"data": demos.distributions(reports)},
        "modules/intent-compiler.html": {
            "plan": demos.plan_steps(reports),
            "requests": {
                "development": demos.request_outcomes(
                    reports, latest["intent_compiler"].development.evaluation.report.data
                ),
                "holdout": demos.request_outcomes(
                    reports, _held_out(latest["intent_compiler"]).evaluation.report.data
                ),
            },
        },
        "modules/contract-breaker.html": {
            "example": demos.counterexample(reports),
            "defects": demos.detection(
                reports, latest["contract_breaker"].development.evaluation.report.data
            ),
        },
        "modules/pipeline-autopsy.html": {"example": demos.lineage(reports)},
    }
    written = {
        reports / path: _page(jinja, path, shared | context) for path, context in pages.items()
    }
    static = files("datafoundry_site") / "static"
    for name in STATIC:
        written[reports / name] = (static / name).read_text(encoding="utf-8")
    written[reports / "kit.css"] = stylesheet()
    written[reports / "scorecard.json"] = (
        json.dumps(
            {"schema_version": 1, "entries": [_plain(entry) for entry in scored]},
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )
    readme = root / "README.md"
    written[readme] = _with_block(
        readme.read_text(encoding="utf-8"),
        jinja.get_template("readme.md.j2").render(**shared).strip() + "\n",
    )
    return written


def _attempts(reports: Path, scored: list[Entry]) -> dict[str, Any]:
    """What the page of dropped ideas shows. Two of them are scorecard entries already."""
    by_id = {entry.id: entry for entry in scored}
    sql, first, ranker = by_id["ic-prompt-version-3"], by_id["pa-010"], by_id["pa-020"]
    if not _held_out(sql).misses or sql.development.misses:
        raise ReportError("prompt version 3 no longer meets development and misses the holdout")
    return {
        "embeddings": attempts.embeddings(reports),
        "recalibration": attempts.recalibration(reports),
        "sdv": attempts.sdv(reports),
        "privacy": attempts.privacy(reports),
        "sql": sql,
        "ranked": next(check for check in first.development.checks if check.key == "AC@1"),
        "ranker": ranker,
    }


def _held_out(entry: Entry) -> Result:
    if entry.holdout is None:
        raise ReportError(f"{entry.id} has no holdout")
    return entry.holdout


def _page(jinja: Environment, path: str, context: dict[str, Any]) -> str:
    depth = path.count("/")
    text = jinja.get_template(f"{path}.j2").render(root="../" * depth, path=path, **context)
    # Template indentation and blank lines are not part of the page.
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+\n", "\n", text)).strip() + "\n"


def _with_block(readme: str, block: str) -> str:
    if len(README_BLOCK.findall(readme)) != 1:
        raise ReportError("README.md needs one scorecard:start and scorecard:end pair")
    return README_BLOCK.sub(lambda found: found[1] + block + found[2], readme)


def _plain(entry: Entry) -> dict[str, Any]:
    """One entry as JSON: the site's own explorer reads it, and so can anything else."""
    return {
        "id": entry.id,
        "label": entry.label,
        "module": entry.module.id,
        "module_name": entry.module.name,
        "version": entry.release.version if entry.release else None,
        "tag": entry.tag,
        "date": entry.on.isoformat(),
        "state": "released"
        if entry.release
        else "not released"
        if entry.candidate
        else "development",
        "summary": entry.summary,
        "evaluations": [_plain_result(result) for result in entry.results],
    }


def _plain_result(result: Result) -> dict[str, Any]:
    evaluation = result.evaluation
    return {
        "split": evaluation.split,
        "name": evaluation.name,
        "evidence": evaluation.evidence,
        "benchmark": evaluation.benchmark,
        "caveat": evaluation.caveat,
        "started_at": result.started.isoformat(),
        "report": evaluation.report.data,
        "page": evaluation.report.page,
        "checks_met": result.met if result.checks else None,
        "checks": [
            {
                "name": check.key,
                "text": check.text,
                "measured": check.measured,
                "passed": check.passed,
                "interval_95": [round(check.rate.low, 3), round(check.rate.high, 3)]
                if check.rate
                else None,
                "decision": check.rate.decision if check.rate else None,
            }
            for check in result.checks
        ],
        "metrics": [
            {"name": metric.name, "text": metric.text, "meaning": metric.meaning}
            for metric in result.metrics
        ],
        "comparison": {
            "measure": result.comparison.measure,
            "value": round(result.comparison.ours, 4),
            "baselines": {name: round(value, 4) for name, value in result.comparison.baselines},
        }
        if result.comparison
        else None,
        "facts": dict(result.facts),
    }


def _jinja() -> Environment:
    jinja = environment("datafoundry_site", "templates")
    jinja.undefined = StrictUndefined
    jinja.trim_blocks = jinja.lstrip_blocks = True
    jinja.globals |= {"repo": REPO, "docs": f"{REPO}/blob/main"}
    jinja.filters |= {"two": lambda value: f"{value:.2f}", "day": _day}
    return jinja


def _day(value: Any) -> str:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return f"{value.day} {value:%B %Y}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true", help="Fail on an out of date file.")
    parser.add_argument("--root", type=Path, default=Path(), help="The repository's folder.")
    args = parser.parse_args(argv)
    try:
        generated = render(args.root)
    except (ValidationError, ValueError, OSError) as error:
        print(f"The site was not built: {error}", file=sys.stderr)
        return 1
    stale = [
        path
        for path, text in generated.items()
        if not path.is_file() or path.read_bytes() != text.encode("utf-8")
    ]
    names = ", ".join(path.relative_to(args.root).as_posix() for path in stale)
    if args.check:
        if stale:
            print(f"Out of date: {names}. Run: uv run datafoundry-site", file=sys.stderr)
        return 1 if stale else 0
    for path in stale:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(generated[path].encode("utf-8"))
    print(f"Wrote {names}" if stale else "Every generated file is up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
