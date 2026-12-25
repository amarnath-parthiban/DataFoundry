"""The Sources port, filled through `schema_archaeologist.api` only (ticket 408).

The registry is the permission list: only a registered DataSource with a snapshot can be read,
and never one marked production (issue #185).
Keys are the declared ones and those a person accepted with a Verdict; Findings are those of the
source's latest completed AnalysisRun on its latest snapshot, and so are the joins, read from
its SchemaGraph by the graph's own rule for use (ADR 0020). Passwords come from the caller,
which reads them from each source's environment variable.
"""

from intent_compiler.runtime.outcome import Source
from intent_compiler.validation.catalog import ColumnInfo, JoinInfo, SourceInfo, TableInfo
from schema_archaeologist import api as sa


class SchemaArchaeologistSources:
    def __init__(self, adapters: sa.Adapters) -> None:
        self._adapters = adapters

    def source(self, name: str) -> SourceInfo | None:
        try:
            data_source = sa.readable_source(self._adapters, name)
        except sa.ProductionSourceError as error:
            kind = sa.get_source(self._adapters, name).kind.value
            return SourceInfo(name=name, kind=kind, snapshot_id=None, refusal=str(error))
        except sa.CatalogError:
            return None
        snapshots = sa.list_snapshots(self._adapters, name)
        if not snapshots:
            return SourceInfo(name=name, kind=data_source.kind.value, snapshot_id=None)
        latest = snapshots[0]
        accepted, findings, joins = self._judged(latest.id)
        structure = latest.structure
        declared: dict[str, list[tuple[str, ...]]] = {}
        for key in structure.keys:
            declared.setdefault(key.asset, []).append(key.columns)
        tables = tuple(
            TableInfo(
                qualified_name=asset.qualified_name,
                columns=tuple(
                    ColumnInfo(
                        name=column.name,
                        data_type=column.data_type,
                        family=sa.type_family(column.data_type),
                        nullable=column.nullable,
                    )
                    for column in asset.columns
                ),
                keys=tuple(
                    dict.fromkeys(
                        [
                            *declared.get(asset.qualified_name, []),
                            *accepted.get(asset.qualified_name, []),
                        ]
                    )
                ),
                findings=tuple(findings.get(asset.qualified_name, [])),
            )
            for asset in structure.assets
        )
        return SourceInfo(
            name=name,
            kind=data_source.kind.value,
            snapshot_id=str(latest.id),
            tables=tables,
            joins=joins,
        )

    def _judged(
        self, snapshot_id: object
    ) -> tuple[dict[str, list[tuple[str, ...]]], dict[str, list[str]], tuple[JoinInfo, ...] | None]:
        """Accepted Keys, Findings and usable Relationships of the snapshot's latest completed
        AnalysisRun."""
        runs = [
            run
            for run in sa.list_runs(self._adapters)
            if run.snapshot_id == snapshot_id and run.status == "completed"
        ]
        accepted: dict[str, list[tuple[str, ...]]] = {}
        findings: dict[str, list[str]] = {}
        if not runs:
            return accepted, findings, None
        report = sa.build_report(self._adapters, runs[0].id)
        for claim in report.claims:
            verdict = report.verdicts.get(claim.id)
            if isinstance(claim, sa.InferredKey) and verdict and verdict.decision == "accept":
                accepted.setdefault(claim.asset, []).append(claim.columns)
            if isinstance(claim, sa.Finding):
                findings.setdefault(claim.asset, []).append(claim.message)
        joins = tuple(
            JoinInfo(
                child_table=item.child_asset,
                child_columns=item.child_columns,
                parent_table=item.parent_asset,
                parent_columns=item.parent_columns,
            )
            for item in sa.schema_graph(self._adapters, runs[0].id).relationships
            if item.use
        )
        return accepted, findings, joins

    def connection(self, name: str, password: str | None) -> Source:
        data_source = sa.readable_source(self._adapters, name)
        return Source(kind=data_source.kind.value, url=data_source.url, password=password)

    def current_structure(self, name: str, password: str | None) -> dict[str, str]:
        data_source = sa.readable_source(self._adapters, name)
        structure = self._adapters.reader.read(data_source, password)
        return {
            asset.qualified_name: TableInfo(
                qualified_name=asset.qualified_name,
                columns=tuple(
                    ColumnInfo(
                        name=column.name,
                        data_type=column.data_type,
                        family=sa.type_family(column.data_type),
                        nullable=column.nullable,
                    )
                    for column in asset.columns
                ),
            ).structure_hash()
            for asset in structure.assets
        }
