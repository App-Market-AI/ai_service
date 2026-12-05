# AppMarketAI — Sharded Capacity v3.0

## Task

V3-03.

## Responsibility

Sharded Capacity управляет глобальными ресурсами
AI Service без обязательной единственной
глобальной блокировки.

## Storage

Capacity shards находятся внутри одной
PostgreSQL database.

Physical database sharding не используется.

## Topology

Default shard count: 8.

Shard identifiers:

    0 .. shard_count - 1

Tenant mapping:

    tenant_id % shard_count

Shard count является частью persistent topology.

Изменение количества шардов требует
контролируемого resharding.

## Global Limits

Global active: 200.
Global pending admission: 1000.
Global outstanding: 1200.

Сумма выделенных лимитов всех шардов
должна равняться соответствующим
глобальным ограничениям.

## Counters

Pending соответствует количеству ACCEPTED Run.

Active соответствует количеству RUNNING Run.

Outstanding:

    pending + active

Сумма counters tenants одного shard
должна соответствовать counters этого shard.

## Admission

Новый Run требует доступной ёмкости
одновременно у tenant и shard.

## Recovery

REQUEUE может превышать pending admission
threshold, но не hard outstanding limit.

## Capacity Operations

- ADMIT.
- CLAIM.
- RELEASE_PENDING.
- RELEASE_ACTIVE.
- REQUEUE.

Арифметика переиспользует CapacityPolicy.

## Allocation

Initial capacity allocation uses divmod.

Remainders are assigned to lower shard IDs.

All capacity limits remain positive.

Initial allocation creates empty shards.

Existing registry migration must preserve
all counters and accepted research.

## Rebalancing

Capacity rebalancing changes limits,
not tenant mapping or research ownership.

A transfer must preserve:

- Global active limits.
- Global pending admission limits.
- Global outstanding limits.
- Existing pending counters.
- Existing active counters.
- Local hard capacity invariants.

Rebalancing must not increase an existing
pending admission overflow.

## Lock Order

Normal operations:

    Shard -> Tenant -> Run -> Lease -> Child

Two-shard transfer:

    Lower shard ID -> Higher shard ID

All affected shard changes must be committed
inside one PostgreSQL transaction.

## Audit

CapacityTopology validates global allocations
and tenant-to-shard counter consistency.

Complete topology validation must not run
in every admission or claim transaction.

Database audit requires a consistent snapshot.

## Current Scope

V3-03 implements pure domain models.

PostgreSQL migration, repositories,
persistent topology and automatic rebalancing
are implemented in subsequent tasks.

## Tests

    make test-shard-capacity

    make check-shard-capacity

## PostgreSQL Migration — V3-04

Revision:

    a3c04f8b1201

Previous revision:

    6c3521ce2a0d

New tables:

- ai_capacity_topology.
- ai_capacity_shard.

Updated table:

- ai_tenant_capacity.

## Persistent Topology

Initial shard count is fixed at eight.

Global limits are loaded from the existing
ai_global_capacity singleton.

Shard count is not dynamically changed
through environment variables.

## Migration Invariants

- Existing ResearchRun records are preserved.
- Tenant limits and weights are preserved.
- Tenant admission state is preserved.
- Virtual runtime is preserved.
- Existing capacity counters must match actual runs.
- Tenant mappings are deterministic.
- Shard counters must match tenant counters.
- Sum of allocated limits equals global limits.
- Pending admission overflow is allowed.
- Hard active and outstanding limits are enforced.

## Migration Failure

Migration must fail if existing counters
are inconsistent.

Migration must fail if the initial shard
allocation cannot fit existing runs.

No automatic deletion or cancellation
of existing research is permitted.

## Deployment Cutover

V3-04 and V3-05 form one deployment cutover.

Legacy capacity writers must remain stopped.

The legacy ai_global_capacity table is retained
until the repository migration is completed.

Sharded capacity is not active until
the repository cutover is validated.

## Downgrade

Downgrade is permitted only while the legacy
and sharded registries remain consistent.

Rebalanced shard limits must not be
silently discarded.

## Deferred Fields

is_claimable is deferred until its lifecycle
and time-dependent update policy are defined.

## Tests

    make test-shard-capacity-migration

    make check-shard-capacity-migration

## Repository Cutover — V3-05

AI Service uses sharded capacity accounting.

Authoritative tables:

- ai_capacity_topology.
- ai_capacity_shard.
- ai_tenant_capacity.

The legacy ai_global_capacity table is removed
after registry consistency validation.

## Admission Locking

StartResearch uses:

    tenant_id -> shard_id -> shard lock

Idempotency is rechecked after the shard lock.

Tenant capacity is locked or initialized
only after the shard lock.

## Transaction Guards

Locked capacity handles belong to one
active PostgreSQL transaction.

Handles cannot be reused after commit
or rollback.

Normal capacity transactions use one shard.

Nested capacity transactions are unsupported.

## Persistent Mapping

Shard count is read from PostgreSQL topology.

The runtime does not change shard count.

Tenant mapping is validated on every
locked tenant acquisition.

## Atomic Operations

The following operations update both
shard and tenant counters:

- ADMIT.
- CLAIM.
- RELEASE_PENDING.
- RELEASE_ACTIVE.
- REQUEUE.

Repository flushes changes.

Unit of Work owns commit and rollback.

## Concurrency

Transactions targeting different shards
can execute independently.

Transactions targeting the same shard
are serialized through row locks.

## Deployment

All legacy writers must be stopped
before the V3-04 and V3-05 migrations.

New writers start only after both
migrations are successfully applied.

## Validation

    make test-shard-capacity-repository

    make test-capacity-cutover-migration

    make check-shard-capacity-repository

Full admission regression remains
part of V3-06.
