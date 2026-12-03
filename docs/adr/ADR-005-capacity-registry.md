# ADR-005 — Tenant and Global Capacity Registry

## Status

Proposed

## Context

AI Service должен ограничивать количество ожидающих
и выполняемых исследований.

Необходимо предотвращать перегрузку системы
и монополизацию ресурсов отдельной организацией.

## Alternatives

1. COUNT(*) по таблице ai_research_runs.
2. Redis distributed counters.
3. PostgreSQL transactional capacity registry.
4. Distributed sharded capacity counters.

## Decision

Использовать PostgreSQL transactional capacity registry.

Предлагаемые таблицы:

- ai_tenant_capacity.
- ai_global_capacity.

Tenant Capacity содержит:

- tenant_id.
- pending_runs.
- active_runs.
- max_pending_runs.
- max_active_runs.
- max_outstanding_runs.
- weight.
- virtual_runtime.
- updated_at.

Global Capacity содержит:

- id.
- pending_runs.
- active_runs.
- max_pending_runs.
- max_active_runs.
- max_outstanding_runs.
- updated_at.

Outstanding вычисляется как:

    pending_runs + active_runs

Outstanding не является независимым
изменяемым счётчиком.

## Initial Limits

Tenant:

    max_active_runs = 5
    max_pending_runs = 20
    max_outstanding_runs = 25

Global:

    max_active_runs = 200
    max_pending_runs = 1000
    max_outstanding_runs = 1200

Значения являются предварительными.

## Lock Order

Для операций, изменяющих capacity:

1. Global Capacity.
2. Tenant Capacity.
3. Research Run.

Если требуется несколько tenant rows,
они блокируются в детерминированном порядке.

Нельзя блокировать Global Capacity после Research Run.

## Counter Transitions

StartResearch:

    pending + 1

Claim:

    pending - 1
    active + 1

Recovery:

    pending + 1
    active - 1

Accepted terminalization:

    pending - 1

Running terminalization:

    active - 1

## Recovery Policy

Обычный pending admission limit применяется
к созданию новых исследований.

Recovery ранее принятого исследования может
превысить обычный pending admission limit,
но не увеличивает outstanding.

Нельзя потерять принятое исследование только
из-за исчерпания лимита приёма новых runs.

## Invariants

1. Pending неотрицателен.
2. Active неотрицателен.
3. Capacity изменяется атомарно со статусом.
4. Claim не превышает active capacity.
5. StartResearch не превышает outstanding capacity.
6. Повторная финализация не освобождает слот повторно.
7. Redis не является authoritative capacity registry.

## Consequences

Advantages:

- Атомарный контроль ёмкости.
- Защита от concurrent admission.
- Возможность tenant fairness.

Trade-offs:

- Global Capacity row может стать hot row.
- Необходим строгий lock order.
- Необходима периодическая проверка согласованности
  counters и Research Runs.

Шардирование capacity рассматривается только
после подтверждения необходимости нагрузочными тестами.

## Validation

- Parallel admission.
- Parallel claim.
- Negative counter prevention.
- Queue full.
- Duplicate StartResearch.
- Double finalization.
- Recovery with full pending queue.
- Capacity reconciliation.
- Lock contention measurement.

## Related Tasks

- D-03
- D-06
- D-07
- E-02
- E-03
- E-05
- F-04
- F-05
- M-02
- M-03
