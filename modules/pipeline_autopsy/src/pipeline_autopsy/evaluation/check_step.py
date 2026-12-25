"""A pipeline check step: Schema Archaeologist looks for broken references (ticket 218, #83).

It stands in for a check that a real pipeline would run after a Job. The analysis uses the
in-memory adapters, so it needs no app database and no LLM, and nothing of it is kept but the
facet on the Job's output (ADR 0024).
"""

from pathlib import Path
from typing import Any

import duckdb

from pipeline_autopsy.ingestion.openlineage import (
    BROKEN_REFERENCES_SCHEMA,
    BrokenReference,
    BrokenReferencesFacet,
)
from schema_archaeologist import api as sa

# The least share of a column's values that must match before Schema Archaeologist considers a
# Relationship. Its default of 0.9 suits a database that is mostly sound: a failure that breaks
# more than a tenth of the values hides the Relationship, and with it the Finding. Here any
# overlap makes a candidate, and the scoring model's confidence decides.
MIN_CONTAINMENT = 0.01


def check_references(
    connection: duckdb.DuckDBPyConnection, tables: tuple[str, ...], copy: Path, *, trace_id: str
) -> dict[str, Any]:
    """The broken-references facet for these `<schema>.<table>` names, analysed in a new DuckDB
    file `copy`, since a DataSource is a file that is opened read-only."""
    quoted = copy.as_posix().replace("'", "''")
    connection.execute(f"ATTACH '{quoted}' AS checked")
    for table in tables:
        schema = table.split(".")[0]
        connection.execute(f"CREATE SCHEMA IF NOT EXISTS checked.{schema}")
        connection.execute(f"CREATE TABLE checked.{table} AS SELECT * FROM {table}")
    connection.execute("DETACH checked")
    adapters = sa.in_memory()
    source = sa.add_source(adapters, name="warehouse", url=f"duckdb:///{copy.as_posix()}")
    sa.take_snapshot(adapters, source, None)
    config = sa.RunConfig(
        model=adapters.model, model_sha256=adapters.model_sha256, min_containment=MIN_CONTAINMENT
    )
    run = sa.analyze(adapters, source, None, trace_id=trace_id, config=config)
    facet = BrokenReferencesFacet(
        _producer=f"urn:datafoundry:schema-archaeologist:{run.algorithm_version}",
        _schemaURL=BROKEN_REFERENCES_SCHEMA,
        findings=tuple(
            BrokenReference(
                claim=claim.subject_key,
                distinctCount=int(claim.evidence.observations["dependent_distinct"]),
                missingCount=int(claim.evidence.observations["missing_distinct"]),
            )
            for claim in sa.get_claims(adapters, run.id)
            if claim.kind == "finding" and claim.finding == "orphaned_values"
        ),
    )
    return facet.model_dump(by_alias=True, mode="json")
