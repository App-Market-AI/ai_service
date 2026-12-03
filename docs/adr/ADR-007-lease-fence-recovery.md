# ADR-007 — Lease, Fence and Sweeper Recovery

## Status

Proposed

## Context

Worker может завершиться во время выполнения
аналитического исследования.

Необходимо восстановить исследование и исключить
записи устаревшего Worker.

## Alternatives

1. Permanent Worker Ownership.
2. Redis Distributed Lock.
3. Worker directly reclaims expired running runs.
4. PostgreSQL Lease + Fence + Sweeper Recovery.

## Decision

Использовать PostgreSQL Lease, Fencing Token
и отдельный AI Sweeper.

Worker захватывает только accepted runs.

Sweeper отвечает за recovery expired running runs.

Не используются два независимых механизма
reclaim и requeue одновременно.

## Initial Configuration

    WORKER_LEASE_SECONDS = 60
    WORKER_HEARTBEAT_SECONDS = 15
    WORKER_MAX_ATTEMPTS = 3
    SWEEPER_INTERVAL_SECONDS = 10
    DEFAULT_RUN_DEADLINE_SECONDS = 120

## Claim

При успешном Claim:

- status = running.
- worker_id устанавливается.
- lease_until устанавливается.
- attempt увеличивается.
- fence увеличивается.
- capacity обновляется.
- создаётся durable event.

Claim выполняется одной транзакцией.

## Heartbeat

Heartbeat продлевает lease только если:

- status = running.
- worker_id совпадает.
- fence совпадает.
- lease ещё не истёк.
- deadline не истёк.

При отсутствии обновлённой строки
Worker прекращает выполнение.

## Fencing

Каждая обычная worker-owned запись проверяет:

- run_id.
- status.
- worker_id.
- fence.
- lease_until.
- deadline_at.

Для child rows необходимо атомарно проверять
владение run внутри той же транзакции.

Fencing защищает PostgreSQL mutations,
но не гарантирует отмену внешних запросов.

## Recovery

Sweeper обрабатывает runs с истёкшим lease.

Порядок проверки:

1. Текущий status.
2. Deadline.
3. Cancellation.
4. Lease expiration.
5. Attempt limit.
6. Unknown LLM Operations.
7. Checkpoint compatibility.

Если recovery разрешён:

    running -> accepted

При этом:

- Worker ownership очищается.
- Lease очищается.
- Fence сохраняется.
- Attempt сохраняется.
- Active capacity уменьшается.
- Pending capacity увеличивается.
- Создаётся recovery event.

Следующий Claim увеличивает Fence и Attempt.

Если recovery невозможен:

    running -> failed

либо:

    running -> cancelled

согласно lifecycle policy.

## Sweeper Leadership

Предлагается использовать PostgreSQL
session-level advisory lock.

Lock удерживается выделенным соединением.

При потере соединения leadership считается потерянным.

Каждая recovery transaction дополнительно
проверяет состояние run и использует row locks.

Leadership не заменяет транзакционную защиту.

## Invariants

1. Expired lease не продлевается обычным heartbeat.
2. Старый Worker не может записать новый результат.
3. Recovery не увеличивает attempt.
4. Recovery не увеличивает outstanding.
5. Terminal Run не восстанавливается.
6. Unknown paid operation не повторяется вслепую.
7. Sweeper не выполняет LangGraph.
8. Потеря leadership не должна приводить
   к двойному изменению capacity.

## Consequences

Advantages:

- Восстановление после падения Worker.
- Защита от stale writes.
- Единая модель recovery.

Trade-offs:

- Дополнительные heartbeat transactions.
- Recovery latency зависит от lease и sweeper interval.
- Требуется защита всех связанных записей.
- Необходимо отдельное соединение для leadership lock.

## Validation

- Worker crash after claim.
- Worker crash during LLM call.
- Heartbeat with expired lease.
- Wrong fencing token.
- Stale checkpoint write.
- Recovery after deadline.
- Attempts exhausted.
- Concurrent sweepers.
- Leadership loss.

## Related Tasks

- E-03
- E-04
- E-05
- F-01
- F-02
- F-04
- F-06
- H-08
- I-08
- M-05
