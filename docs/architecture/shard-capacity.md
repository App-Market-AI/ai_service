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
