# AppMarketAI — Scheduling Domain v3.0

## Task

V3-02.

## Ownership

Scheduling является ответственностью AI Service.

AI Worker Service получает исследования
через Internal Execution gRPC API.

## Eligibility

Исследование доступно для назначения, если:

- Status is ACCEPTED.
- available_at <= database time.
- deadline_at > database time.
- Cancellation has not been requested.
- attempt < max_attempts.
- Tenant active capacity is available.
- Shard active capacity is available.

Admission blocking не запрещает выполнение
ранее принятых исследований.

## Scheduling Cost

Стоимость определяется сохранённым
effective token budget исследования.

    cost_units = max(
        1,
        ceil(max_total_tokens / 10000)
    )

Token budget является оценочной стоимостью,
а не фактическим потреблением ресурсов.

## Weighted Virtual Runtime

После успешного Claim:

    virtual_runtime += cost_units / weight

Tenant weight: 1..10.

Virtual runtime:

    NUMERIC(28,12)

Rounding:

    ROUND_HALF_UP

## Tenant Ordering

    virtual_runtime ASC
    tenant_id ASC

## Research Ordering

    effective_priority DESC
    available_at ASC
    created_at ASC
    run_id ASC

## Priority and Aging

LOW = 0
NORMAL = 1
HIGH = 2

MVP research uses NORMAL priority.

Aging increases the effective priority
once per 30 seconds, up to HIGH.

Waiting time is measured from available_at.

## Idle Credit

    max(current, reference - credit, 0)

Reference selection and persistence
are implemented during E-02.

## Capacity Scope

Domain selection operates within one
capacity scope.

Shard mapping and cross-shard selection
are implemented separately.

## Lease and Fencing

Fence starts at zero.

Every successful Claim increments fence.

Heartbeat and Recovery do not increment fence.

Lease is active only when:

    now < expires_at

Worker ownership is validated by AI Service.

## Transaction Boundary

Domain selection does not persist changes.

Claim must atomically update:

- Research status.
- Attempt.
- Fence.
- Lease.
- Shard capacity.
- Tenant capacity.
- Virtual runtime.
- Durable event.
- Command receipt.

No external I/O inside PostgreSQL transactions.

## Validation

    make test-scheduling-domain

    make check-scheduling-domain

## Status

Pure domain policy is implemented in V3-02.

SQL scheduling, sharded capacity,
batch claim and internal gRPC integration
remain separate implementation tasks.
