"""Real runs of the pinned Schemathesis against the sample service (about 10 s each)."""

from starlette.types import Receive, Scope, Send

from contract_breaker import api
from contract_breaker.application.run import local_settings, run_contract
from contract_breaker.evaluation.sample_service import SPEC_PATH, create_app, serve
from contract_breaker.infrastructure.network import resolve
from contract_breaker.infrastructure.repositories import InMemoryContractRunRepository
from contract_breaker.infrastructure.schemathesis_cli import SchemathesisCli
from contract_breaker.infrastructure.spec import read_spec


def test_the_clean_sample_breaks_no_check() -> None:
    run = api.run(api.in_memory(), "sample", trace_id="t")

    assert run.violations == ()
    assert run.engine_version == "4.35.0"
    assert run.requests > 500
    assert not run.cut_short


def test_one_defect_is_found_on_its_operation_and_nothing_else() -> None:
    runs = api.in_memory()

    run = api.run(runs, "sample", trace_id="t", defects=["author_without_name"])

    assert [v.key for v in run.violations] == [
        ("response_schema_conformance", "GET", "/authors/{author_id}")
    ]
    assert run.defects == ("author_without_name",)
    assert api.get_run(runs, run.id) == run


def test_a_users_service_receives_no_unsafe_method() -> None:
    """Counted by the service itself, not from the engine's own report."""
    sample = create_app(frozenset())
    methods: set[str] = set()

    async def counting(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            methods.add(scope["method"])
        await sample(scope, receive, send)

    with serve(counting) as url:
        run_contract(
            SchemathesisCli(),
            str(SPEC_PATH),
            url,
            local_settings(seed=0, rate_per_s=1000, max_time_s=20),
            resolve=resolve,
            read_spec=read_spec,
            runs=InMemoryContractRunRepository(),
            trace_id="t",
        )

    assert "GET" in methods
    assert methods <= {"GET", "HEAD", "OPTIONS"}
