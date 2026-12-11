"""A refusal names its rule by a stable code, the Step and the field (ticket 406)."""

from pydantic import BaseModel, ConfigDict


class Issue(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    message: str
    step: str | None = None
    field: str | None = None

    def describe(self) -> str:
        where = ".".join(part for part in (self.step, self.field) if part)
        return (
            f"[{self.code}] {where}: {self.message}" if where else f"[{self.code}] {self.message}"
        )


class IntentRefusedError(Exception):
    """Raised by a pass that fails: nothing after it runs and no Plan is made."""

    def __init__(self, issues: list[Issue]) -> None:
        super().__init__("; ".join(issue.describe() for issue in issues))
        self.issues = tuple(issues)

    @classmethod
    def one(
        cls, code: str, message: str, *, step: str | None = None, field: str | None = None
    ) -> "IntentRefusedError":
        return cls([Issue(code=code, message=message, step=step, field=field)])
