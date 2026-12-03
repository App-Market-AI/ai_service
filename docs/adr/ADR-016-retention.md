# ADR-016 — Retention and Deleted Evidence

## Status

Proposed

## Context

AI Service сохраняет аналитические результаты,
события, evidence, checkpoints и LLM operations.

Необходимо ограничить рост хранилищ
и корректно обрабатывать удаление исходных отзывов.

## Alternatives

1. Unlimited retention.
2. Immediate deletion after run completion.
3. Time-based retention with controlled cleanup.

## Decision

Использовать time-based retention.

Согласованный срок хранения
аналитических результатов, evidence и событий:

    30 days

Предлагается рассчитывать retention
от terminal finished_at.

Active Runs не удаляются обычной retention cleanup.

## Retention Scope

Требуется отдельная policy для:

- Research Runs.
- Research Results.
- Run Events.
- Review Evidence.
- Metric Evidence.
- Checkpoints.
- LLM response payloads.
- LLM financial ledger.
- Idempotency records.
- Analytics Cache.
- Observability data.

Сроки хранения финансового ledger
и idempotency tombstones согласовываются отдельно.

## Cleanup

Cleanup выполняется ограниченными batch operations.

Необходимо:

- Избегать длительных table locks.
- Использовать подходящие индексы.
- Контролировать WAL и autovacuum.
- Не удалять данные активного run.
- Учитывать foreign key dependencies.

Partitioning вводится после измерения
реального объёма данных и нагрузки.

## Deleted Source Policy

Если исходный отзыв удалён в Analytics Service:

1. Новое исследование не использует удалённый отзыв.
2. Evidence получает подтверждённый deleted source status.
3. Исторический аналитический ответ не переписывается.
4. Источник отображается как удалённый или недоступный.

STALE и NOT_FOUND не считаются автоматически
подтверждением удаления источника.

## Historical Answer

Сохранённый ответ является историческим
результатом исследования.

Отдельно сохраняется metadata
об актуальности его источников.

Исторический ответ не считается
актуальным состоянием рынка без нового исследования.

## Invariants

1. Active run сохраняется до терминализации.
2. Deleted evidence не используется в новых исследованиях.
3. Historical answer не переписывается автоматически.
4. Retention не удаляет финансовый ledger
   раньше утверждённого срока.
5. Cleanup не нарушает idempotency guarantee.
6. Неограниченное хранение промптов и отзывов запрещено.

## Consequences

Advantages:

- Контролируемый рост PostgreSQL.
- Прозрачность исторических источников.
- Ограничение объёма хранимых пользовательских данных.

Trade-offs:

- Необходимы периодические cleanup operations.
- WatchRun replay имеет ограниченный горизонт.
- Необходимо отдельно определить
  правила обязательного удаления чувствительных данных.

## Validation

- Terminal result expiration.
- Active run preservation.
- Checkpoint cleanup.
- Event cleanup.
- Deleted evidence marking.
- Historical answer immutability.
- Idempotency after cleanup.
- Bounded cleanup transaction.

## Related Tasks

- J-01
- J-07
- K-03
- L-05
- L-06
