# AI Service V2 — Research Registry

## Document Information

- Task: D-02
- Specification: 1.1
- Status: Proposed

## Primary Table

ai_research_runs is the authoritative source of:

- Research lifecycle.
- Immutable identity.
- Idempotency payload.
- Effective limits.
- Worker ownership.
- Lease and fence.
- Aggregate budget and resource counters.

## Identity

Run and request IDs use UUID.

Tenant and user IDs use positive BIGINT.

The tenant ID must belong to an unambiguous
tenant namespace defined by Backend Service.

## Idempotency

UNIQUE (tenant_id, request_id).

Payload hash is a 32-byte SHA-256 digest.

The database constraint prevents duplicate runs.

Application-level idempotency is implemented in D-06.

## Budget

Monetary values use NUMERIC(18,9).

Confirmed usage, inflight reservations and unknown
reservations are tracked separately.

Actual overruns must be persisted.

An overrun does not authorize new reservations.

## Lifecycle

RUNNING requires worker ownership and lease.

Non-running states must not retain worker ownership.

Terminal states require finished_at and expires_at.

CHECK constraints validate individual row snapshots.

Transactional guards validate lifecycle transitions.

## Indexes

Accepted queue:

    tenant_id, available_at, created_at, run_id

Expired lease:

    lease_until, run_id

Expired deadline:

    deadline_at, run_id

Retention:

    expires_at, run_id

All working indexes use status-based partial predicates.

## Migration

Initial revision:

    d97dc1c8f76c

V2 research runs revision:

    6b02a1c8d4e7

The existing table is altered in place.

UUID-to-BIGINT identity changes are allowed
only for an empty research table.

Nonempty databases require explicit identity mapping.

The migration uses transactional PostgreSQL DDL.

## Rollback

Downgrade is supported only for an empty runs table.

Nonempty downgrade is rejected to prevent data loss.

## Security

Database constraints do not provide tenant isolation.

PostgreSQL RLS and restricted database roles
must be implemented before durable API admission.

## Related Tasks

- D-01: Domain models.
- D-03: Tenant and global capacity.
- D-04: Budget and events.
- D-05: Unit of Work.
- D-06: Durable StartResearch.
- L-04: PostgreSQL RLS.

## Tests

    make test-research-run-model

    make test-research-migration

    make check-research-migration
