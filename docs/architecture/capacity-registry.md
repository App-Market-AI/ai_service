# AI Service V2 — Capacity Registry

## Document Information

- Task: D-03
- Specification: 1.1
- Status: Proposed

## Source of Truth

PostgreSQL is the authoritative capacity registry.

Tables:

- ai_global_capacity
- ai_tenant_capacity

Legacy ai_tenant_slots must not remain an
independent source of counters.

## Counters

Pending runs correspond to ACCEPTED.

Active runs correspond to RUNNING.

Outstanding runs equal pending plus active.

Terminal runs do not consume capacity.

## Limits

Default tenant limits:

- Active: 5
- Pending admission: 20
- Outstanding: 25

Initial global limits:

- Active: 200
- Pending admission: 1000
- Outstanding: 1200

## Recovery

Recovery may exceed the pending admission threshold.

Recovery must preserve outstanding capacity.

Existing accepted research must not be discarded
because the admission threshold is exhausted.

## Lock Order

All capacity-changing operations follow:

    Global -> Tenant -> Run

External network I/O must not execute while
capacity locks are held.

## Transactions

CapacityRepository does not commit transactions.

Capacity changes and ResearchRun transitions must
be committed atomically with durable events.

A locked capacity object must not be reused
outside its transaction.

## Fair Scheduling

Tenant weight is between 1 and 10.

Virtual runtime is stored as an exact decimal.

Fairness, aging and runtime advancement are
implemented during stage E.

## Reconciliation

Capacity counters must match actual run statuses.

Drift detection is required.

Automatic correction must use transactional
locking and an audited maintenance workflow.

## Migration

Legacy UUID slots require an explicit identity
mapping if existing rows are present.

Counters are initialized from ResearchRun statuses.

Unsafe downgrade is rejected.

## Security

Database roles and RLS are implemented in L-04.

Capacity limits are not an authorization mechanism.

## Tests

    make test-capacity-unit

    make test-capacity-integration

    make check-capacity
