# ADR-010 — Durable LLM Operations and Unknown Outcome

## Status

Proposed

## Context

Worker может потерять соединение с LLM Provider
после отправки платного запроса.

В этом случае невозможно автоматически определить,
был ли запрос выполнен и оплачиваем ли он.

## Alternatives

1. Automatically retry every failed request.
2. Store LLM results only in LangGraph checkpoints.
3. Durable LLM Operation Ledger.
4. Provider-native idempotency only.

## Decision

Использовать PostgreSQL durable operation ledger:

    ai_llm_operations

Каждая логическая LLM-операция получает
стабильный execution key.

Execution key учитывает:

- run_id.
- graph_version.
- node.
- branch_id.
- iteration.
- logical operation purpose.

Отдельные разрешённые provider attempts
должны иметь собственные durable идентификаторы.

## Operation States

Предлагаемые состояния:

- reserved.
- in_progress.
- succeeded.
- failed.
- unknown.

## Execution Flow

1. Find logical operation.
2. Reuse confirmed successful result when available.
3. Validate current execution context.
4. Reserve budget.
5. Create durable attempt.
6. Acquire global rate quota.
7. Persist in_progress state.
8. Commit.
9. Execute provider request.
10. Persist result and settlement.

Provider call выполняется вне DB transaction.

## Unknown Outcome

Если запрос мог быть отправлен,
но подтверждённый результат отсутствует:

    operation_status = unknown

Unknown operation не повторяется автоматически.

Резерв сохраняется как unknown exposure.

## Retry Policy

Retry разрешается только при доказуемо безопасном
исходе предыдущей попытки.

Необходимо учитывать:

- Provider error classification.
- Remaining budget.
- Remaining deadline.
- Retry-After.
- Global RPM/TPM.
- Cancellation.
- Maximum attempts.

HTTP 5xx или timeout сами по себе
не гарантируют отсутствие оплаты.

## Fallback Policy

Fallback на другую модель разрешён только если:

- Предыдущая операция подтверждённо не была выполнена.
- Разрешена fallback model.
- Доступен бюджет.
- Доступна provider quota.
- Не истёк deadline.

Fallback после ambiguous timeout запрещён.

## Reconciliation

При наличии provider-supported механизма
можно уточнить состояние операции.

Если подтверждение невозможно:

- Unknown exposure сохраняется.
- Run не остаётся running бесконечно.
- Применяется Result Quality Policy.
- Возможен FAILED с llm_outcome_unknown.
- Возможен PARTIAL только при достаточных
  подтверждённых данных.

Поздняя reconciliation может уточнить usage,
но не изменяет терминальный статус и ответ.

## Invariants

1. Нет слепого повторного выполнения unknown operation.
2. Нет платного вызова без durable attempt.
3. Успешно сохранённая операция переиспользуется.
4. Logical operation и physical attempt различаются.
5. Ledger settlement идемпотентен.
6. Ownership не подменяется provider result.

## Consequences

Advantages:

- Защита от неконтролируемых повторных расходов.
- Восстановление после падений.
- Достоверный учёт операций.

Trade-offs:

- Возможны консервативные UNKNOWN outcomes,
  даже когда запрос фактически не отправился.
- Нельзя гарантировать exactly-once provider execution
  без поддержки со стороны провайдера.
- Необходима отдельная reconciliation policy.

## Validation

- Crash before reservation.
- Crash after reservation.
- Crash after in_progress commit.
- Timeout after request dispatch.
- Provider response before settlement crash.
- Duplicate settlement.
- Recovery with completed operation.
- Recovery with unknown operation.
- Late provider reconciliation.

## Related Tasks

- H-03
- H-04
- H-06
- H-07
- H-08
- H-09
- I-08
- M-04
- M-05
