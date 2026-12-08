"""Event names the use cases emit (`.wayfinder/013-events-and-execution-ids.md`, ticket 309).

Events carry ids, counts and timings only: never a request, a response or a credential.
"""

CONTRACT_RUN_STARTED = "contract_run.started"
CONTRACT_RUN_COMPLETED = "contract_run.completed"
CONTRACT_VIOLATION_RECORDED = "contract_violation.recorded"
CONTRACT_VIOLATION_REPLAYED = "contract_violation.replayed"
CONTRACT_VERDICT_RECORDED = "contract_verdict.recorded"
