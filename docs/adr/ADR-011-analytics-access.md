# ADR-011 — Analytics Access, Cache and Verification

## Status

Accepted

## Context

Analytics Service является владельцем
аналитических данных платформы.

AI Service должен использовать достоверные метрики
и подтверждённые версии отзывов.

## Alternatives

1. Direct ClickHouse access.
2. Direct Qdrant access.
3. Shared analytics database.
4. Typed gRPC Analytics Client.

## Decision

AI Service взаимодействует с Analytics Service
исключительно через gRPC.

Используются:

AppAnalyticsService:

- SearchApps.
- GetAppDetails.
- SearchAppsByCategory.
- FindCompetitorApps.

ReviewAnalyticsService:

- SemanticSearch.
- GetPublishedReview.
- BatchGetPublishedReviews.
- GetAppReviewSummary.
- GetAppReviewTrend.

## Request Context

Каждый вызов передаёт tenant_id и user_id
из сохранённого Research Run.

LLM не может изменять identity.

## App Resolution

Если query не содержит app_id:

- Triage определяет название приложения.
- SearchApps возвращает кандидатов.
- Выбирается подтверждённый app_id.
- При необходимой неоднозначности возвращается CLARIFY.

LLM не придумывает app_id.

## Verification

SemanticSearch возвращает кандидатов.

До использования текста отзывов
в аналитическом контексте необходимо
выполнить BatchGetPublishedReviews.

Максимальный batch:

    50 references

К анализу допускаются только
подтверждённые PUBLISHED evidence.

STALE, DELETED, NOT_FOUND и FORBIDDEN
не допускаются к новому анализу как verified reviews.

## Retry

Разрешён один дополнительный RPC attempt
при gRPC UNAVAILABLE.

Не выполняются автоматические retry для:

- INVALID_ARGUMENT.
- PERMISSION_DENIED.
- UNAUTHENTICATED.
- RESOURCE_EXHAUSTED.
- DEADLINE_EXCEEDED.
- NOT_FOUND.

## Timeout

Предлагаемый logical call timeout:

    3 seconds

Timeout ограничивается remaining run deadline.

Он включает ожидание bulkhead,
RPC execution, backoff и retry.

## Cache

Используется Redis TTL Cache.

Предлагаемые TTL:

- SearchApps: 300 seconds.
- GetAppDetails: 300 seconds.
- SearchAppsByCategory: 300 seconds.
- FindCompetitorApps: 60 seconds.
- GetAppReviewSummary: 60 seconds.
- GetAppReviewTrend: 60 seconds.
- SemanticSearch: 30 seconds.

Verification не использует cached result
как подтверждение актуальности evidence.

Cache key включает tenant identity,
RPC operation, normalized parameters
и cache schema version.

## Data Version

Data Version является fingerprint результата.

Data Version не является глобальным
механизмом автоматической инвалидации.

Каждая аналитическая метрика сохраняет:

- source RPC.
- app_id.
- country.
- language.
- requested period.
- actual period when available.
- data_version.
- collected_at.

## Resilience

Analytics Client использует:

- Async gRPC Channel.
- Typed DTO.
- Bulkhead.
- Circuit Breaker.
- Scoped Deadline.
- Bounded Retry.
- Error Mapping.

Redis Cache failure:

    fail-open

Обычные Analytics limits сохраняются.

## Invariants

1. Нет прямого доступа к ClickHouse.
2. Нет прямого доступа к Qdrant.
3. Нет прямого доступа к Analytics PostgreSQL.
4. Нет неподтверждённых отзывов в verified context.
5. LLM не заменяет Analytics aggregation.
6. No data и dependency failure различаются.
7. Metrics сохраняют provenance.

## Consequences

Advantages:

- Чёткое владение аналитическими данными.
- Проверяемые источники.
- Единая модель отказоустойчивости.

Trade-offs:

- Дополнительные gRPC round trips.
- Ограниченная freshness TTL Cache.
- Отсутствие глобального snapshot между RPC.

## Validation

- All nine Analytics RPC.
- Context propagation.
- App resolution ambiguity.
- Batch verification.
- Stale evidence.
- Cache isolation.
- Cache expiration.
- Unavailable retry.
- Circuit breaker.
- Concurrent tool budget.

## Related Tasks

- G-01
- G-02
- G-03
- G-04
- G-05
- G-06
- G-07
- I-04
- I-05
- I-06
- I-07
- I-09
