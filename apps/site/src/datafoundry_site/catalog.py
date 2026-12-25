"""The release catalogue, `reports/catalog.json`: what each release is, and which report files hold
its results.

It never holds a result. Every number on the site is read from the report file an evaluation names
(`results.py`), so a figure cannot drift from the report it came from. Loading fails on anything
missing, unknown or inconsistent; nothing is filled in.
"""

import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

ModuleId = Literal[
    "schema_archaeologist",
    "data_mirage",
    "intent_compiler",
    "contract_breaker",
    "pipeline_autopsy",
]
Split = Literal["development", "holdout"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Module(_Strict):
    id: ModuleId
    name: Text
    slug: Annotated[str, StringConstraints(pattern=r"^[a-z]+(-[a-z]+)*$")]
    tag_prefix: Annotated[str, StringConstraints(pattern=r"^[a-z]{2}-v$")]
    capability: Text
    purpose: Text
    since_release: Text | None  # what `main` has that the latest release does not


class ReportRef(_Strict):
    format: Literal[
        "archaeologist", "archaeologist_holdout", "mirage", "autopsy", "contract", "intent"
    ]
    data: Text
    page: Text | None


class Evaluation(_Strict):
    split: Split
    # Which set of cases, when a release scores more than one; they are never pooled.
    name: Text | None = None
    evidence: Literal["benchmark", "simulated"]
    benchmark: Text
    method: Text
    caveat: Text | None = None
    report: ReportRef


class Artifact(_Strict):
    label: Text
    path: Text


class Release(_Strict):
    module: ModuleId
    version: Annotated[str, StringConstraints(pattern=r"^\d+\.\d+\.\d+$")]
    tagged: AwareDatetime
    summary: Text
    evaluations: tuple[Evaluation, ...]
    no_holdout: Text | None = None
    limitations: Annotated[tuple[Text, ...], Field(min_length=1)]
    artifacts: tuple[Artifact, ...]

    @model_validator(mode="after")
    def _complete(self) -> "Release":
        name = f"{self.module} {self.version}"
        splits = [evaluation.split for evaluation in self.evaluations]
        pair = ["development", "holdout"]
        if splits != ["development"] and (not splits or splits != pair * (len(splits) // 2)):
            raise ValueError(f"{name}: evaluations must be development, then its holdout")
        if len(splits) > 2:
            names = [evaluation.name for evaluation in self.evaluations]
            sets = names[::2]
            if None in sets or len(set(sets)) != len(sets) or names[1::2] != sets:
                raise ValueError(f"{name}: name each pair of evaluations, once")
        if ("holdout" in splits) == (self.no_holdout is not None):
            raise ValueError(f"{name}: give a holdout, or say in no_holdout why there is none")
        return self

    @property
    def key(self) -> str:
        return f"{self.module}-{self.version}"


class Candidate(_Strict):
    """A version scored for a release that then was not made. Its holdout was opened, so its result
    stays on the scorecard."""

    module: ModuleId
    name: Text
    date: date
    summary: Text
    evaluations: tuple[Evaluation, Evaluation]
    limitations: Annotated[tuple[Text, ...], Field(min_length=1)]
    artifacts: tuple[Artifact, ...]

    @model_validator(mode="after")
    def _opened(self) -> "Candidate":
        if [evaluation.split for evaluation in self.evaluations] != ["development", "holdout"]:
            raise ValueError(f"{self.module} {self.name}: give development, then the holdout")
        return self


class DevelopmentRun(_Strict):
    """An evaluation of `main` since a release. Preliminary: nothing is tagged."""

    module: ModuleId
    date: date
    summary: Text
    evaluation: Evaluation

    @model_validator(mode="after")
    def _development_only(self) -> "DevelopmentRun":
        if self.evaluation.split != "development":
            raise ValueError(f"{self.module}: a development run opens no holdout")
        return self


class Catalog(_Strict):
    schema_version: Literal[1]
    modules: tuple[Module, ...]
    releases: tuple[Release, ...]
    candidates: tuple[Candidate, ...]
    development_runs: tuple[DevelopmentRun, ...]

    @model_validator(mode="after")
    def _consistent(self) -> "Catalog":
        ids = [module.id for module in self.modules]
        for label, values in (
            ("module", ids),
            ("slug", [module.slug for module in self.modules]),
            ("tag prefix", [module.tag_prefix for module in self.modules]),
            ("release", [release.key for release in self.releases]),
            ("candidate", [(item.module, item.name) for item in self.candidates]),
        ):
            if len(set(values)) != len(values):
                raise ValueError(f"duplicate {label} in {values}")
        used = {release.module for release in self.releases} | {
            run.module for run in self.development_runs
        }
        if used != set(ids):
            raise ValueError(f"modules {sorted(ids)} and released modules {sorted(used)} differ")
        for module in ids:
            releases = [release for release in self.releases if release.module == module]
            if not releases:
                raise ValueError(f"{module} has no release")
            versions = [_version(release.version) for release in releases]
            tagged = [release.tagged for release in releases]
            if versions != sorted(versions) or tagged != sorted(tagged):
                raise ValueError(f"{module}: list releases oldest first, versions and dates rising")
            for run in self.development_runs:
                if run.module == module and run.date < tagged[-1].date():
                    raise ValueError(f"{module}: a development run is older than its last release")
        return self

    def module(self, module_id: str) -> Module:
        return next(module for module in self.modules if module.id == module_id)

    def tag(self, release: Release) -> str:
        return self.module(release.module).tag_prefix + release.version


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def load(reports: Path) -> Catalog:
    """The validated catalogue. Every path in it names a file inside `reports`."""
    catalog = Catalog.model_validate_json((reports / "catalog.json").read_text(encoding="utf-8"))
    scored: list[Release | Candidate] = [*catalog.releases, *catalog.candidates]
    evaluations = [evaluation for item in scored for evaluation in item.evaluations]
    evaluations += [run.evaluation for run in catalog.development_runs]
    paths = [artifact.path for item in scored for artifact in item.artifacts]
    for evaluation in evaluations:
        paths += [evaluation.report.data]
        paths += [evaluation.report.page] if evaluation.report.page else []
    root = reports.resolve()
    for path in paths:
        target = (reports / path).resolve()
        if re.match(r"^[/\\]|^[A-Za-z]:|\\", path) or not target.is_relative_to(root):
            raise ValueError(f"{path} is not a relative path inside {reports}")
        if not target.is_file():
            raise ValueError(f"{path} does not exist in {reports}")
    return catalog


def before(started: datetime, release: Release) -> bool:
    """Whether an evaluation started before its release was tagged."""
    return started.astimezone(UTC) <= release.tagged.astimezone(UTC)
