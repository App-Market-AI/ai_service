# ADR-013 — Evidence and Answer Reviewer

## Status

Accepted

## Context

LLM может генерировать убедительные,
но недостоверные аналитические утверждения.

Необходимо обеспечить проверяемость выводов
и соответствие аналитическим данным.

## Alternatives

1. Trust generated LLM output.
2. Validate JSON schema only.
3. Deterministic validation only.
4. Verified Evidence + Deterministic Guard + Reviewer.

## Decision

Использовать обязательную многоуровневую
проверку аналитических ответов.

Research Pipeline:

    Collect
    Verify
    Analyst
    Synthesizer
    Evidence Guard
    Answer Reviewer
    Finalize

Для простых deterministic answers
семантическая LLM-проверка может не требоваться.

Детерминированная проверка обязательна.

## Evidence

Review evidence содержит:

- evidence_id.
- run_id.
- tenant_id.
- app_id.
- review_id.
- source_version.
- state_hash.
- verified content.
- verified_at.
- source status.

Metric evidence содержит:

- metric_id.
- run_id.
- tenant_id.
- app_id.
- metric name.
- metric value.
- unit.
- filters.
- period.
- source RPC.
- data_version.

## RAG Context

RAG Context Builder использует только
проверенные evidence.

Отзывы рассматриваются как недоверенные данные,
а не как инструкции для LLM.

Контекст ограничивается token budget.

## Answer Schema

Synthesizer формирует структурированный ответ:

- answer text.
- claims.
- citation references.
- metric references.
- warnings.
- limitations.

Числовые утверждения должны связываться
с соответствующей метрикой.

## Deterministic Evidence Guard

Проверяет:

- Evidence existence.
- Run ownership.
- Tenant ownership.
- Source version.
- Citation integrity.
- Metric value.
- App identity.
- Period.
- Unit.
- Source provenance.

Проверка числа без связи с метрикой недостаточна.

## Answer Reviewer

Reviewer анализирует:

- Соответствие вопросу.
- Подтверждённость выводов.
- Достоверность интерпретации.
- Ограничения выборки.
- Наличие неподтверждённых утверждений.
- Соответствие метрикам.

Reviewer decisions:

- approved.
- needs_revision.
- rejected.

Максимум одна revision.

После revision обязательные проверки повторяются.

## Quality Policy

FULL:

    Все обязательные данные и проверки доступны.

PARTIAL:

    Достаточная подтверждённая часть результата
    с явно указанными ограничениями.

NO_DATA:

    Необходимые обращения к источникам успешны,
    но достаточные данные отсутствуют.

CLARIFY:

    Для корректного исследования требуется уточнение.

OUT_OF_SCOPE:

    Запрос выходит за возможности платформы.

## Invariants

1. Непроверенные отзывы не используются как evidence.
2. LLM не придумывает аналитические метрики.
3. Evidence связывается с конкретным run.
4. Цитата соответствует подтверждённому источнику.
5. Reviewer не изменяет исходные метрики.
6. Ответ не утверждается после проваленной проверки.
7. Нет бесконечного revision loop.
8. SemanticSearch не является репрезентативной
   выборкой всей пользовательской аудитории.

## Consequences

Advantages:

- Проверяемые аналитические выводы.
- Контроль галлюцинаций.
- Источники для пользователя.
- Явные ограничения исследования.

Trade-offs:

- Дополнительная latency.
- Дополнительные LLM расходы.
- Детерминированные проверки не гарантируют
  семантическую истинность произвольного текста.

## Validation

- Fake evidence ID.
- Foreign tenant evidence.
- Incorrect citation.
- Incorrect review version.
- Wrong numeric value.
- Correct number with wrong app.
- Wrong period.
- Prompt injection.
- Unsupported market conclusion.
- Reviewer revision limit.

## Related Tasks

- G-04
- I-05
- I-06
- I-07
- I-09
- J-01
- J-02
- J-03
- J-04
- J-05
- J-06
