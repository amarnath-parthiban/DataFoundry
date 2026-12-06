"""The rows the CLI's list commands print and the HTTP API returns, newest first."""

import uuid
from collections import Counter

from data_mirage import api as mirage
from schema_archaeologist import api

Row = dict[str, object]


def sources(adapters: api.Adapters) -> list[Row]:
    return [
        {
            "name": s.name,
            "kind": s.kind.value,
            # No password is stored, but a query string may hold another secret.
            "url": s.url.split("?")[0],
            "created": s.added_at.isoformat(timespec="seconds"),
        }
        for s in api.list_sources(adapters)
    ]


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
        }
        for d in records.list(run, series)
    ]
