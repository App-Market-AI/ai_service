# ADR-008 — Unit of Work and Atomic Transactions

## Status

Accepted

## Context

Изменение состояния исследования затрагивает
несколько связанных сущностей PostgreSQL.

Необходимо исключить частично сохранённые операции.

## Alternatives

1. Repository commits independently.
2. Transaction per SQL operation.
3. Application-owned Unit of Work.

## Decision

Использовать Application-owned Unit of Work.

Application Use Case определяет
границу бизнес-транзакции.

UnitOfWork выполняет:

- BEGIN.
- COMMIT.
- ROLLBACK.

Repository выполняет операции
в переданной транзакции.

Repository не выполняет самостоятельный COMMIT.

## Atomic Operations

Обязательные атомарные операции:

### StartResearch

- Idempotency check.
- Admission check.
- Create run.
- Initialize budget.
- Update capacity.
- Append accepted event.

### Claim

- Select eligible tenant.
- Select eligible run.
- Update ownership.
- Increment attempt and fence.
- Update capacity.
- Append started event.

### Recovery

- Validate current state.
- Validate recovery eligibility.
- Clear ownership.
- Update status.
- Update capacity.
- Append recovery event.

### Finalization

- Validate transition.
- Validate ownership or recovery authority.
- Save terminal status.
- Save result or error.
- Save usage.
- Save warnings.
- Release capacity.
- Append terminal event.

### LLM Reservation

- Validate ownership.
- Validate budget.
- Reserve resources.
- Create durable operation.

## Transaction Boundaries

Длительные операции выполняются вне
открытых бизнес-транзакций PostgreSQL.

Запрещено удерживать транзакцию во время:

- Analytics gRPC.
- OpenRouter HTTP.
- ожидания Rate Limiter.
- выполнения длительного AI inference.
- отправки событий медленному WatchRun client.

## Invariants

1. Нет частичной финализации.
2. Нет accepted run без инициализированного бюджета.
3. Нет Claim без изменения ownership.
4. Нет изменения capacity без перехода состояния.
5. Нет двойного освобождения capacity.
6. Нет платного вызова внутри повторяемой DB transaction.

## Consequences

Advantages:

- Согласованность Research Registry.
- Предсказуемый rollback.
- Возможность безопасной транзакционной обработки.

Trade-offs:

- Необходим строгий transaction ownership.
- Необходим единый lock order.
- Требуются integration tests на реальном PostgreSQL.

## Validation

- Commit.
- Rollback.
- Duplicate finalization.
- Crash before commit.
- Crash after commit.
- Deadlock handling.
- Concurrent transactions.
- Cross-repository atomicity.

## Related Tasks

- D-05
- D-06
- D-07
- E-03
- E-05
- F-04
- F-05
- H-04
- K-01
