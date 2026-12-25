"""Event names the use cases emit (`.wayfinder/013-events-and-execution-ids.md`).

Events carry ids, counts and timings only: never a value and never an `errorMessage`.
"""

INGEST_COMPLETED = "ingest.completed"
INVESTIGATION_STARTED = "investigation.started"
INVESTIGATION_COMPLETED = "investigation.completed"
INVESTIGATION_FAILED = "investigation.failed"
NARRATION_COMPLETED = "narration.completed"
NARRATION_FAILED = "narration.failed"
SUSPECT_VERDICT_RECORDED = "suspect_verdict.recorded"
RECOVERY_PLAN_RECORDED = "recovery_plan.recorded"
