# ADR-009 — Research Budget and LLM Gateway

## Status

Proposed

## Context

AI Service использует платные LLM-вызовы.

Параллельные агенты могут одновременно запрашивать
выполнение нескольких операций.

Необходимо исключить неавторизованные расходы
и конкурентное превышение бюджета.

## Alternatives

1. Контроль бюджета только в памяти Worker.
2. Redis budget counters.
3. Separate PostgreSQL ai_run_budgets registry.
4. Authoritative budget fields in ai_research_runs.

## Decision

Использовать PostgreSQL authoritative budget.

Предлагается хранить агрегированный per-run budget
в ai_research_runs.

Отдельные операции хранятся
в ai_llm_operations.

Не допускается существование двух независимых
authoritative budget registries.

Если будет выбрана отдельная ai_run_budgets,
дублирующие authoritative поля run удаляются
или становятся производными.

## Ownership

Backend Service отвечает за:

- Subscription.
- User balance.
- Organization balance.
- Global customer spending policy.
- Billing.

AI Service отвечает за:

- Per-run budget.
- LLM call count.
- Analytics tool call count.
- Token usage.
- Cost reservation.
- Settlement.
- Usage reporting.

## Proposed Limits

    max_cost_usd = 0.05
    max_llm_calls = 10
    max_tool_calls = 20
    deadline_seconds = 120

Значения являются предварительными.

Backend может передать меньшие limits.

AI Service применяет серверные ceilings.

Отсутствующий limit и явно переданный ноль
должны иметь однозначно определённую семантику.

## Money Representation

Python:

    Decimal

PostgreSQL:

    NUMERIC

Предпочтительный точный wire format:

    decimal string

Окончательный protobuf format утверждается в C-01.

## Budget Invariant

    spent + reserved + unknown + new_reservation <= limit

Reserved и Unknown являются разными,
непересекающимися категориями средств.

## Reservation

Перед платной операцией:

1. Проверить текущую ownership.
2. Проверить cancellation и deadline.
3. Получить Model Policy.
4. Оценить максимально допустимую стоимость.
5. Проверить доступный бюджет.
6. Создать durable operation.
7. Зарезервировать бюджет.
8. Зафиксировать транзакцию.

После этого операция может быть допущена
к вызову провайдера через Global Rate Limiter.

Если Rate Limiter не разрешил отправку запроса,
неиспользованный резерв должен быть безопасно освобождён.

## Settlement

После подтверждённого результата:

- Reserved уменьшается.
- Spent увеличивается на фактическую стоимость.
- Token Usage сохраняется.
- Operation status обновляется.

Все изменения выполняются атомарно.

## Cost Overrun

Если фактическая стоимость превышает резерв:

- Сохраняется фактический расход.
- Фиксируется budget overrun.
- Новые платные операции запрещаются.
- Создаётся alert.

Фактическая стоимость не должна искусственно
уменьшаться для соответствия лимиту.

## LLM Gateway

LLM Gateway является единственной разрешённой
точкой доступа к OpenRouter.

Gateway контролирует:

- Model Registry.
- Pricing.
- Token Estimation.
- Budget Reservation.
- Rate Limiting.
- Durable Operations.
- Retry.
- Fallback.
- Structured Output.
- Settlement.

## Tool Budget

Предлагается учитывать каждый фактический
исходящий Analytics RPC attempt.

BatchGetPublishedReviews считается одним RPC attempt
независимо от количества переданных references.

Cache hit не расходует RPC attempt budget.

Для защиты от циклов дополнительно используется
ограничение количества graph steps и tool invocations.

Окончательная политика утверждается до G-03.

## Invariants

1. Нет платного вызова без durable reservation.
2. Нет платного вызова без provider quota.
3. Нет прямого обращения агентов к OpenRouter.
4. Concurrent reservations не превышают доступный бюджет.
5. Unknown operations удерживают соответствующие средства.
6. Usage не теряется при FAILED или CANCELLED.
7. Terminal Research не инициирует новые платные операции.

## Consequences

Advantages:

- Контроль расходов.
- Атомарное резервирование.
- Восстановление после Worker crash.
- Централизованное управление моделями.

Trade-offs:

- Дополнительные PostgreSQL transactions.
- Необходима актуальная Model Pricing Policy.
- Точная верхняя граница расходов зависит
  от правил тарификации провайдера.

## Validation

- Concurrent reservations.
- Insufficient budget.
- Decimal precision.
- Zero budget.
- Rate limiter failure.
- Settlement.
- Cost estimation overflow.
- Cancellation during paid operation.
- Worker crash after reservation.

## Related Tasks

- C-01
- D-04
- G-03
- H-01
- H-02
- H-03
- H-04
- H-05
- H-09
- M-04
