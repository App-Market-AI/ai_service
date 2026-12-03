# ADR-006 — Fair-share Scheduler

## Status

Proposed

## Context

Глобальная FIFO Queue позволяет организации
с большим количеством запросов занять
значительную часть ресурсов системы.

Необходимо обеспечить tenant fairness.

## Alternatives

1. Global FIFO.
2. Priority Queue.
3. Round-robin per tenant.
4. Weighted Fair-share Scheduling.

## Decision

Использовать Weighted Fair-share Scheduling.

Scheduler сначала выбирает подходящего tenant,
после чего выбирает исследование внутри tenant.

Tenant считается eligible, если:

- pending_runs > 0.
- active_runs < max_active_runs.
- Global Active Capacity доступна.
- Существует подходящий accepted run.

Research Run считается eligible, если:

- status = accepted.
- deadline_at не истёк.
- attempts не исчерпаны.
- Отсутствует блокирующий cancel request.

В рамках tenant используется FIFO
с детерминированным tie-breaker.

## Scheduling Policy

Предлагается использовать:

- Tenant Weight.
- Virtual Runtime.
- Queue Age.
- Active Capacity.

Начальный tenant weight:

    1

Упрощённый virtual runtime increment:

    estimated_run_weight / tenant_weight

Для MVP estimated_run_weight может быть равен 1.

Конкретная формула, нормализация virtual runtime,
политика aging и обработка idle tenants
утверждаются при реализации E-01.

## Invariants

1. Tenant quota не превышается.
2. Global quota не превышается.
3. Локальный Worker Slot получается до Claim.
4. Выбор tenant и Claim атомарны.
5. Research Run не захватывается дважды.
6. Scheduler не удерживает DB locks во время исполнения.
7. Tenant с небольшой нагрузкой не должен
   бесконечно ожидать из-за noisy neighbor.

## Consequences

Advantages:

- Защита от noisy neighbor.
- Поддержка tenant weights.
- Контролируемое распределение ресурсов.

Trade-offs:

- Более сложный SQL по сравнению с FIFO.
- Необходимость хранения scheduling metadata.
- Требуется измерение fairness under load.

## Validation

- Multiple tenants.
- Different tenant weights.
- Tenant active limit.
- Global active limit.
- Concurrent workers.
- Noisy neighbor.
- Starvation prevention.
- Expired run exclusion.

## Related Tasks

- E-01
- E-02
- E-03
- E-06
- E-07
- M-02
