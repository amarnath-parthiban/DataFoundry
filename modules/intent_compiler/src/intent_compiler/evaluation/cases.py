"""Ticket 409's case files: development (`cases.json`) and the sealed holdout, one file over
Northwind (`holdout.json`) and one over Chinook (`holdout_chinook.json`). Development is version
1. Both holdout files are version 3, written afresh because versions 1 and 2 were opened for
Intent Compiler 0.1.0 and 0.2.0 (ticket 409); those are in tags `ic-v0.1.0` and `ic-v0.2.0`.

A `compile` case holds a reference Intent written by hand, in the written form as JSON, whose
result is the expected result: it is computed by running the reference at evaluation time and
never stored as rows. A `refuse` case holds the expected reason class. A case is never edited to
fit a result: a change bumps the version.
"""

import json
from importlib.resources import files
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from intent_compiler.ir.model import Intent, Read
from intent_compiler.parser.written_form import load_document

CasesVersion = Literal[1, 2, 3]  # development is version 1; both holdouts are version 3
ReasonClass = Literal["out_of_scope", "unknown_data", "ambiguous"]
CaseSet = Literal["development", "holdout", "holdout_chinook"]
_FILES: dict[CaseSet, str] = {
    "development": "cases.json",
    "holdout": "holdout.json",
    "holdout_chinook": "holdout_chinook.json",
}


class Case(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z][0-9]{2}$")
    request: str = Field(min_length=1, max_length=2000)
    expect: Literal["compile", "refuse"]
    reason_class: ReasonClass | None = None
    reference: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _matches_outcome(self) -> Self:
        if self.expect == "compile" and (self.reference is None or self.reason_class):
            raise ValueError(f"{self.id}: a compile case has a reference and no reason class")
        if self.expect == "refuse" and (self.reference is not None or not self.reason_class):
            raise ValueError(f"{self.id}: a refuse case has a reason class and no reference")
        return self


class CaseFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: CasesVersion
    case_set: CaseSet
    source: str
    # The schema the references name; a copy on SQLite has its tables in `main` instead.
    schema_name: str
    cases: tuple[Case, ...]

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        ids = [case.id for case in self.cases]
        if len(set(ids)) != len(ids):
            raise ValueError("case ids repeat")
        return self


def load_cases(case_set: CaseSet = "development") -> CaseFile:
    text = files("intent_compiler").joinpath("evaluation", _FILES[case_set]).read_text("utf-8")
    return CaseFile.model_validate(json.loads(text))


def reference_intent(case: Case, cases: CaseFile, schema: str) -> Intent:
    """The case's reference Intent, reading its tables from `schema`."""
    if case.reference is None:
        raise ValueError(f"{case.id} is a refuse case")
    intent = load_document(case.reference)
    prefix = f"{cases.schema_name}."
    steps = [
        step.model_copy(update={"table": f"{schema}.{step.table.removeprefix(prefix)}"})
        if isinstance(step, Read)
        else step
        for step in intent.steps
    ]
    return intent.model_copy(update={"steps": tuple(steps)})
