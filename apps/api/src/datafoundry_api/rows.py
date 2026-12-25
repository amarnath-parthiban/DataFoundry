"""The rows the CLI's list commands print and the HTTP API returns, newest first."""

import uuid
from collections import Counter
from datetime import UTC, datetime
from urllib.parse import urlsplit

from contract_breaker import api as contract
from data_mirage import api as mirage
from intent_compiler import api as intent
from pipeline_autopsy import api as autopsy
from schema_archaeologist import api

Row = dict[str, object]
NOT_RECORDED = "not recorded"  # no Git, or a run stored before its commit was kept


def sources(adapters: api.Adapters) -> list[Row]:
    return [
        {
            "name": s.name,
            "kind": s.kind.value,
            # No password is stored, but a query string may hold another secret.
            "url": s.url.split("?")[0],
            "created": s.added_at.isoformat(timespec="seconds"),
            "production": s.production,
        }
        for s in api.list_sources(adapters)
    ]


def overview(
    adapters: api.Adapters,
    records: mirage.DatasetRepository,
    store: autopsy.Store,
    intents: intent.IntentStore,
    contracts: contract.ContractRunRepository,
) -> dict[str, list[Row]]:
    """Each source with its latest run and the claims that wait for a Verdict there, and the ten
    latest executions of any module. `place` is the page's address for that kind of record."""
    names = {s.id: s.name for s in api.list_sources(adapters)}
    by_snapshot = {s.id: names[s.data_source_id] for s in api.list_snapshots(adapters)}
    analyses = [(by_snapshot[run.snapshot_id], run) for run in api.list_runs(adapters)]
    copies = records.list(None, None)
    latest: dict[str, api.AnalysisRun] = {}
    for name, run in analyses:  # newest first
        latest.setdefault(name, run)
    copied = Counter(copy.data_source for copy in copies)
    found: list[Row] = []
    for name in names.values():
        last = latest.get(name)
        waiting = None
        if last is not None and last.status == "completed":
            report = api.build_report(adapters, last.id)
            claims = (*report.claims, *report.undecided)
            waiting = sum(claim.id not in report.verdicts for claim in claims)
        found.append(
            {
                "name": name,
                "run": str(last.id) if last else None,
                "started": _seconds(last.started_at) if last else None,
                "status": last.status if last else None,
                "waiting": waiting,
                "datasets": copied[name],
            }
        )
    executions: list[Row] = [
        *(
            _execution("Analysis", "review", run.id, name, run.started_at, run.status)
            for name, run in analyses
        ),
        *(
            _execution("Synthetic dataset", "datasets", c.id, c.data_source, c.created_at, None)
            for c in copies
        ),
        *(
            _execution("Investigation", "investigations", i.id, None, i.created_at, None)
            for i in autopsy.list_investigations(store)
        ),
        *(
            _execution("Contract run", "contracts", r.id, None, r.started_at, None)
            for r in contract.list_runs(contracts)
        ),
        *(
            _execution("Plan run", "plan-runs", r.id, None, r.started_at, r.outcome)
            for r in intents.runs()
        ),
    ]
    executions.sort(key=lambda row: str(row["started"]), reverse=True)
    return {"sources": found, "executions": executions[:10]}


def _execution(
    kind: str, place: str, id_: uuid.UUID, source: str | None, at: datetime, status: str | None
) -> Row:
    return {
        "kind": kind,
        "place": place,
        "id": str(id_),
        "source": source,
        "started": _seconds(at),
        "status": status,
    }


def _seconds(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="seconds")


def snapshots(adapters: api.Adapters, source: str | None = None) -> list[Row]:
    """`unchanged` means the same structure as the source's previous snapshot."""
    names = {s.id: s.name for s in api.list_sources(adapters)}
    found = api.list_snapshots(adapters, source)
    previous: dict[uuid.UUID, str] = {}
    unchanged: dict[uuid.UUID, bool] = {}
    for snapshot in reversed(found):
        unchanged[snapshot.id] = previous.get(snapshot.data_source_id) == snapshot.content_hash
        previous[snapshot.data_source_id] = snapshot.content_hash
    return [
        {
            "id": str(s.id),
            "source": names[s.data_source_id],
            "created": s.taken_at.isoformat(timespec="seconds"),
            "assets": len(s.structure.assets),
            "unchanged": unchanged[s.id],
        }
        for s in found
    ]


def runs(adapters: api.Adapters, source: str | None = None) -> list[Row]:
    """AnalysisRuns with their Key, Relationship and Finding counts."""
    names = {s.id: s.name for s in api.list_sources(adapters)}
    # shortcut: reads every snapshot and every listed run's claims; count in SQL if it gets slow.
    by_snapshot = {s.id: names[s.data_source_id] for s in api.list_snapshots(adapters, source)}
    found: list[Row] = []
    for run in api.list_runs(adapters):
        if run.snapshot_id not in by_snapshot:
            continue
        kinds = Counter(c.kind for c in api.get_claims(adapters, run.id))
        found.append(
            {
                "id": str(run.id),
                "source": by_snapshot[run.snapshot_id],
                "snapshot": str(run.snapshot_id),
                "model": run.config.model.version,
                "status": run.status,
                "keys": kinds["key"],
                "relationships": kinds["relationship"],
                "findings": kinds["finding"],
                "code_commit": run.metadata.code_commit or NOT_RECORDED,
            }
        )
    return found


def datasets(
    records: mirage.DatasetRepository, run: uuid.UUID | None = None, series: str | None = None
) -> list[Row]:
    """SyntheticDatasets, every one or one AnalysisRun's, optionally one series'."""
    return [
        {
            "id": str(d.id),
            "run": str(d.analysis_run_id),
            "series": d.series,
            "seed": d.config.seed,
            "generator": d.config.generator,
            "rows": sum(t.rows for t in d.tables),
            "privacy_warnings": len(d.privacy_risk.warnings),
            "code_commit": d.code_commit or NOT_RECORDED,
        }
        for d in records.list(run, series)
    ]


def plans(store: intent.IntentStore) -> list[Row]:
    """Every compile, a Plan or a refusal, with its Intent's source and origin (issue #189)."""
    found: list[Row] = []
    # shortcut: two queries per Plan; fine for a local store, page or join them past thousands.
    for attempt in store.attempts():
        record = store.intent(attempt.intent_id)
        approvals = store.approvals(attempt.id)
        plan = attempt.plan
        found.append(
            {
                "id": str(attempt.id),
                "source": record.source if record else None,
                "origin": record.origin if record else None,
                "outcome": attempt.outcome,
                "compiled": attempt.compiled_at.isoformat(timespec="seconds"),
                "steps": len(plan.steps) if plan else None,
                "approval_needed": plan.approval_needed if plan else None,
                "approved": any(a.plan_hash == attempt.plan_hash for a in approvals),
            }
        )
    return found


def plan_runs(store: intent.IntentStore) -> list[Row]:
    return [
        {
            "id": str(run.id),
            "plan": str(run.plan_id),
            "started": run.started_at.isoformat(timespec="seconds"),
            "outcome": run.outcome,
            "failed_step": run.failed_step,
            "failure_class": run.failure_class,
            "result_rows": run.result_rows,
            "code_commit": run.code_commit or NOT_RECORDED,
        }
        for run in store.runs()
    ]


# shortcut: loads every Investigation's results to count Suspects, and one query per row for
# its Workflow; fine for a local store, page or join them past thousands.
def investigations(store: autopsy.Store) -> list[Row]:
    """Each Investigation with its WorkflowRun's Workflow and its top counted Suspect, if any."""
    found: list[Row] = []
    for investigation in autopsy.list_investigations(store):
        run = store.workflow_runs.get(investigation.workflow_run_id)
        counted = investigation.counted()
        top = counted[0] if counted else None
        found.append(
            {
                "id": str(investigation.id),
                "workflow": f"{run.namespace}/{run.job_name}" if run else None,
                "workflow_run": str(investigation.workflow_run_id),
                "created": investigation.created_at.isoformat(timespec="seconds"),
                "algorithm_version": investigation.algorithm_version,
                "suspects": len(counted),
                "top_suspect": top.node if top else None,
                "failure_class": top.failure_class if top else None,
                "code_commit": investigation.code_commit or NOT_RECORDED,
            }
        )
    return found


def _contract_run(run: contract.ContractRun | contract.ContractRunSummary) -> Row:
    return {
        "id": str(run.id),
        # A query string may hold a secret. The sample's own address means nothing later.
        "target": "sample" if run.target == "sample" else run.base_url.split("?")[0],
        "spec": run.spec.split("?")[0],
        "started": run.started_at.isoformat(timespec="seconds"),
        "engine_version": run.engine_version,
        "requests": run.requests,
        "cut_short": run.cut_short,
        "code_commit": run.code_commit or NOT_RECORDED,
    }


def contract_runs(store: contract.ContractRunRepository) -> list[Row]:
    """Each ContractRun with its Violation count."""
    return [
        {**_contract_run(run), "violations": run.violations} for run in contract.list_runs(store)
    ]


def contract_run(store: contract.ContractRunRepository, run_id: uuid.UUID) -> Row:
    """One ContractRun and its Violations. It names each field it returns: a stored Violation
    also holds the requests' bodies and headers, and its message can quote the response's body."""
    report = contract.build_report(store, run_id)
    local = " --allow-local" if report.run.target == "local" else ""
    violations: list[Row] = [
        {
            "id": str(id_),
            "check": violation.check,
            "method": violation.method,
            "path": violation.path,
            "status_code": violation.response.status_code,
            # As `contract run` prints them. Without a replay file there is nothing to replay.
            "reproduced": None
            if violation.replays_failed is None
            else contract.outcome(violation).removeprefix("reproduced "),
            # Method and path of each earlier request it needs: no query, header or body.
            "history": None
            if (earlier := report.histories.get(id_)) is None
            else [f"{request.method} {urlsplit(request.url).path}" for request in earlier],
            "replay": None
            if violation.engine_replay is None
            else f"datafoundry contract replay {id_}{local}",
            "verdict": verdict.decision if verdict else None,
            "decided_by": verdict.decided_by if verdict else None,
        }
        for id_, violation, verdict in report.violations()
    ]
    return {**_contract_run(report.run), "violations": violations}
