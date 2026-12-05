# AI Service V2 — Research Domain

## Document Information

- Task: D-01
- Specification: 1.1
- Status: Proposed

## Domain Models

- ResearchRequest.
- ResearchRun.
- ResearchResult.
- ResearchUsage.
- ResearchBudget.
- ResourceReservation.
- ResearchLease.

## Immutability

Domain models are immutable snapshots.

Run identity and effective limits must not change
after durable admission.

State changes are performed through domain policies.

## State Machine

ResearchStateMachine defines structural transitions.

ResearchLifecyclePolicy validates runtime conditions:

- Worker ownership.
- Lease validity.
- Fence.
- Deadline.
- Cancellation.
- Attempts.
- Availability time.

## Time

All timestamps are timezone-aware.

Current time is injected into domain policies.

PostgreSQL time is authoritative for concurrent
database operations.

## Lease

Attempt and fence increase only during claim.

Heartbeat does not increase fence or attempt.

An expired lease cannot be renewed.

Stale workers cannot finalize a run.

## Recovery

Only the Sweeper performs recovery.

Priority:

1. Deadline exceeded.
2. Cancellation requested.
3. Attempts exhausted.
4. Requeue.

## Cancellation

ACCEPTED runs can be cancelled immediately.

RUNNING runs receive a cancellation request.

The worker or sweeper performs terminal finalization.

## Budget

Committed resources include:

- Confirmed usage.
- Inflight reservations.
- Unknown reservations.

Actual provider usage must never be truncated
to fit the configured budget.

Unknown outcomes retain reserved resources.

Overrun prevents new LLM reservations.

## Persistence

Domain models do not import SQLAlchemy, gRPC,
Redis, Analytics clients or LangGraph.

Database adapters are implemented separately.

Domain checks do not replace transactional guards.

## Deferred Implementation

- Durable Research Registry.
- Transactional lifecycle updates.
- Capacity counters.
- Operation-level budget ledger.
- Evidence validation.
- Answer Reviewer.
- Retention.
- PostgreSQL RLS.

## Tests

    make test-research-models
    make test-research-policies
    make test-research-domain
    make check-research-domain
