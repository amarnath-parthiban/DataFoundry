"""Event names the use cases emit (ticket 410, rule 5).

Events carry ids, hashes, rule codes, failure classes, counts and durations: never the Request,
a value, SQL or a model's text.
"""

INTENT_COMPILED = "intent.compiled"
INTENT_REFUSED = "intent.refused"
PLAN_APPROVED = "plan.approved"
PLAN_RUN_STARTED = "plan_run.started"
PLAN_RUN_STEP_FINISHED = "plan_run.step_finished"
PLAN_RUN_COMPLETED = "plan_run.completed"
PLAN_RUN_FAILED = "plan_run.failed"
