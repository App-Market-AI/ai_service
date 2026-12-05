# AI Service V2 — Research Artifacts

## Document Information

- Task: D-04
- Specification: 1.1

## Budget Ownership

The authoritative aggregate budget is stored in
ai_research_runs.

A separate ai_run_budgets table is not required.

Operation-level financial accounting is implemented
in ai_llm_operations during stage H.

## Durable Events

Table: ai_run_events.

Primary key:

    (run_id, seq)

Sequence starts at 1 and increases per run.

Payload must be a JSON object and must not exceed
4096 UTF-8 bytes.

Events must not contain raw reviews, prompts,
credentials or provider responses.

Supported domain event types:

- run_accepted
- run_started
- stage_started
- stage_finished
- warning
- run_requeued
- run_finished

The event sequence counter and event insertion
must be committed atomically.

## Results

Table: ai_run_results.

Primary key:

    run_id

Succeeded runs contain an Answer.

Failed and cancelled runs contain SQL NULL Answer.

All terminal runs must contain Usage and Warnings.

Usage is versioned and may be reconciled after
the run reaches a terminal state.

Answer and finalized_at must not be rewritten
during financial reconciliation.

## Metrics

Table: ai_run_metrics.

Primary key:

    (run_id, metric_id)

Metrics contain:

- Exact decimal value.
- Metric name and unit.
- Application ID.
- Country and language scope.
- Observation period.
- Analytics RPC name.
- Data version.
- Optional snapshot ID.
- Observation timestamp.

Metric values are stored as validated decimal
strings without fixed-scale rounding.

Metrics represent immutable facts obtained
from Analytics Service.

Metric immutability is enforced by repository
policy and database permissions.

## Transactions

Budget changes, lifecycle transitions, capacity
updates, terminal results and durable events must
be committed in the same transaction when they
belong to the same operation.

Child writes require a locked parent run and
appropriate ownership and fencing checks.

## Security

Tenant isolation is inherited through the parent
research run and enforced by application queries
and PostgreSQL RLS.

Foreign keys alone do not provide authorization.

## Migration Safety

Existing incompatible results require an explicit
migration policy.

Downgrade is blocked when metrics or terminal
results exist.

## Tests

    make test-research-artifacts-unit

    make test-research-artifacts-integration

    make check-research-artifacts
