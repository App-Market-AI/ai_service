# AI Service V2 — Definition of Done

## 1. Document Information

- Project: AppMarketAI
- Service: ai_service
- Specification version: 1.1
- Task: A-06
- Status: Proposed

Документ определяет обязательные критерии
завершённости задач, компонентов,
функционального MVP и Production Release.

## 2. Purpose

Definition of Done обеспечивает:

- Единые критерии качества.
- Соответствие архитектуре.
- Воспроизводимое тестирование.
- Надёжность исследований.
- Контроль расходов LLM.
- Tenant isolation.
- Достоверность аналитических ответов.
- Наблюдаемость системы.
- Безопасное развёртывание.

Наличие реализации без соответствующих
проверок не означает завершение задачи.

## 3. Readiness Levels

Поддерживаются четыре уровня готовности:

- Task Ready.
- Component Ready.
- MVP Ready.
- Production Ready.

Task Ready не означает Production Ready.

Нагрузочные показатели считаются
подтверждёнными только после измерений.

## 4. Task Lifecycle

Предлагаемые статусы разработки:

- TODO.
- IN_PROGRESS.
- REVIEW.
- BLOCKED.
- DONE.

### TODO

Задача ещё не выполняется.

### IN_PROGRESS

Выполняется реализация.

### REVIEW

Реализация подготовлена.

Необходимо проверить код, архитектуру,
тесты и Definition of Done.

### BLOCKED

Отсутствует обязательная зависимость,
архитектурное решение или техническая возможность.

Причина блокировки должна быть документирована.

### DONE

Все обязательные критерии задачи выполнены.

Результаты проверок подтверждены.

## 5. General Task Requirements

Каждая задача должна:

1. Иметь идентификатор.
2. Иметь определённый scope.
3. Иметь описание ожидаемого результата.
4. Учитывать зависимости.
5. Соответствовать Accepted ADR.
6. Содержать необходимые тесты.
7. Иметь воспроизводимые команды проверки.
8. Не нарушать существующую функциональность.
9. Содержать актуальную документацию.
10. Пройти Code Review.
11. Пройти Architecture Review.

Не допускается расширять scope
без согласования.

## 6. Code Quality

Обязательные требования:

- Python 3.14.
- Poetry dependency management.
- Type hints для публичных интерфейсов.
- Понятные имена классов и методов.
- Ограниченная сложность функций.
- Корректная обработка исключений.
- Отсутствие необоснованного дублирования.
- Отсутствие hardcoded credentials.
- Dependency Injection.
- Явное управление lifecycle ресурсов.
- Русскоязычные комментарии и docstrings.

Применяются принципы:

- SOLID.
- DRY.
- KISS.
- YAGNI.

Абстракции создаются при наличии
обоснованной необходимости.

## 7. Architecture Requirements

Реализация должна соответствовать:

    docs/ARCHITECTURE.md

    docs/architecture/overview.md

    docs/adr/README.md

Обязательные правила:

1. Domain не зависит от Infrastructure.
2. Application использует Ports.
3. Presentation вызывает Use Cases.
4. Dependency Injection выполняется
   в Composition Root.
5. AI API не запускает LangGraph.
6. Worker выполняет только durable claimed runs.
7. Sweeper не выполняет LangGraph.
8. PostgreSQL является Research Registry.
9. Redis не является Research Registry.
10. Analytics доступен только через gRPC.
11. LLM доступна только через LLM Gateway.
12. Repository не выполняет самостоятельный COMMIT.
13. Внешние вызовы не выполняются
    внутри бизнес-транзакций.
14. Checkpoint не заменяет authoritative state.

При конфликте архитектурных решений
задача не принимается до разрешения конфликта.

## 8. Async and Resource Management

Асинхронные компоненты должны:

- Не блокировать event loop длительными
  синхронными операциями.
- Использовать ограниченную конкурентность.
- Корректно обрабатывать cancellation.
- Использовать timeout и deadlines.
- Закрывать сетевые клиенты.
- Закрывать DB connections и sessions.
- Освобождать semaphore slots.
- Завершать background tasks.
- Поддерживать graceful shutdown.

Нельзя создавать неограниченное
количество asyncio tasks.

CancelledError не должен скрываться
обычной обработкой ошибок.

## 9. PostgreSQL Requirements

PostgreSQL является authoritative источником:

- Research Runs.
- Research Status.
- Research Results.
- Capacity.
- Budget.
- Durable LLM Operations.
- Evidence.
- Run Events.
- Checkpoints.

Обязательные проверки:

- Transaction commit.
- Transaction rollback.
- Foreign keys.
- Unique constraints.
- Check constraints.
- Query timeout.
- Tenant isolation.
- Idempotency.
- Concurrent updates.
- Ownership validation.
- Migration compatibility.

Конкурентные SQL-операции проверяются
на реальном PostgreSQL.

Mocks не заменяют проверки блокировок,
изоляции транзакций и constraints.

## 10. Transaction Requirements

Application Use Case определяет
транзакционную границу.

UnitOfWork отвечает за:

- BEGIN.
- COMMIT.
- ROLLBACK.

Repository выполняет операции
в переданной транзакции.

Обязательные atomic operations:

- StartResearch.
- Claim.
- Recovery.
- Cancellation.
- Finalization.
- Budget reservation.
- Budget settlement.
- Lifecycle event persistence.

Не допускаются частичные изменения,
нарушающие business invariants.

## 11. Idempotency Requirements

StartResearch использует:

    tenant_id + request_id

Одинаковые идентификаторы
и одинаковый payload не создают
повторное исследование.

Изменённый payload с тем же ключом
отклоняется согласно API contract.

Idempotency проверяется
до admission rejection.

Повторная финализация не создаёт:

- Новый terminal result.
- Повторное terminal event.
- Повторное освобождение capacity.

LLM settlement выполняется идемпотентно.

Срок гарантии идемпотентности
определяется retention policy.

## 12. Research Lifecycle Requirements

Допустимые переходы определяются:

    ResearchStateMachine

Обязательные инварианты:

- Terminal status immutable.
- SUCCEEDED requires ResultKind.
- FAILED requires ErrorCode.
- CANCELLED has no ResultKind.
- ACCEPTED and RUNNING have no terminal result.
- Attempt increments only during Claim.
- Recovery does not increment Attempt.

Research Status не определяется
состоянием LangGraph checkpoint.

## 13. Scheduler Requirements

Scheduler должен:

- Использовать durable PostgreSQL queue.
- Проверять eligibility исследования.
- Учитывать tenant capacity.
- Учитывать global capacity.
- Соблюдать согласованную fairness policy.
- Использовать транзакционный Claim.
- Исключать duplicate claims.
- Не захватывать terminal runs.
- Не захватывать expired runs.

Lock order соответствует согласованному ADR.

Concurrency tests должны использовать
несколько независимых транзакций
и несколько Worker processes.

## 14. Worker Requirements

Worker должен:

1. Получить local execution slot.
2. Выполнить transactional Claim.
3. Подтвердить successful COMMIT.
4. Запустить Research Executor.
5. Поддерживать Heartbeat.
6. Проверять cancellation.
7. Проверять deadline.
8. Проверять ownership.
9. Сохранять промежуточные результаты.
10. Выполнить Atomic Finalization.

Любая обычная worker-owned запись
защищается актуальными:

- run_id.
- status.
- worker_id.
- fence.
- lease.
- deadline.

Потерявший ownership Worker
не может завершить исследование
обычной финализацией.

## 15. Capacity Requirements

Authoritative capacity хранится
в PostgreSQL.

Основные инварианты:

    pending_runs >= 0

    active_runs >= 0

    outstanding_runs =
        pending_runs + active_runs

Capacity changes выполняются атомарно
с lifecycle transitions.

Обязательные проверки:

- Concurrent admission.
- Concurrent claim.
- Tenant limit.
- Global limit.
- Queue full.
- Duplicate request.
- Duplicate finalization.
- Recovery with full pending queue.

Recovery ранее принятого run
не должен терять исследование
из-за обычного admission limit.

## 16. Recovery Requirements

Recovery соответствует ADR-007
после его окончательного согласования.

Предусматриваются проверки:

- Worker crash before Claim COMMIT.
- Worker crash after Claim COMMIT.
- Worker crash during Analytics RPC.
- Worker crash during LLM operation.
- Expired Lease.
- Incorrect Fence.
- Checkpoint recovery.
- Attempts exhausted.
- Deadline exceeded.
- Cancellation during recovery.

Не допускается одновременное использование
несогласованных recovery mechanisms.

Терминальное исследование
не запускается повторно.

## 17. gRPC Requirements

Каждый реализованный RPC имеет:

- Protobuf contract.
- Request validation.
- Context validation.
- Explicit DTO mapping.
- Stable error mapping.
- Timeout handling.
- Cancellation handling.
- Integration tests.

Пользовательские RPC:

- StartResearch.
- GetRun.
- CancelRun.
- WatchRun.

Все пользовательские RPC проверяют
необходимую tenant и user identity.

Чужой run не раскрывается.

Health Check не раскрывает credentials
и внутренние чувствительные данные.

Reflection используется согласно
environment policy.

## 18. Analytics Integration Requirements

AI Service использует девять RPC.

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

Для каждого RPC проверяются:

- Contract compatibility.
- Request mapping.
- Response mapping.
- RequestContext.
- Validation.
- Timeout.
- Cancellation.
- Error mapping.

Analytics Client обеспечивает:

- Async channel lifecycle.
- Bulkhead.
- Circuit Breaker.
- Bounded Retry.
- Cache isolation.
- Data Version propagation.

Дополнительный retry разрешён
только при UNAVAILABLE.

AI Service не подключается напрямую
к Analytics PostgreSQL, ClickHouse и Qdrant.

## 19. LLM Gateway Requirements

LLM Gateway является единственной
разрешённой точкой доступа к LLM Provider.

Gateway обеспечивает:

- Model Registry.
- Model Policy.
- Token estimation.
- Cost estimation.
- Durable budget reservation.
- Global RPM/TPM limiting.
- Durable operation ledger.
- Structured Output.
- Retry Policy.
- Fallback Policy.
- Usage accounting.
- Settlement.
- Unknown outcome reconciliation.

Ни один Agent не вызывает OpenRouter
напрямую.

Каждый платный запрос требует
предварительного durable reservation.

## 20. Budget Requirements

Бюджет исследования хранится
в одном authoritative registry.

Финансовые операции используют:

- Python Decimal.
- PostgreSQL NUMERIC.

Проверки бюджета выполняются
транзакционно.

Перед новым резервированием:

    spent
    + reserved
    + unknown
    + new_reservation
    <= limit

Reserved и Unknown не пересекаются.

Проверяются:

- Insufficient budget.
- Concurrent reservations.
- Zero budget.
- Cost precision.
- Duplicate settlement.
- Cancellation.
- Actual cost above reservation.
- Unknown provider outcome.

Если фактическая стоимость превысила резерв,
сохраняется реальная стоимость.

Новые платные операции блокируются
согласно budget policy.

Оценка стоимости не считается абсолютной
гарантией внешнего тарифа провайдера.

## 21. LLM Unknown Outcome Requirements

Если запрос мог быть выполнен провайдером,
но подтверждённый результат отсутствует:

    operation_status = unknown

Обязательные правила:

- Unknown exposure сохраняется.
- Blind retry запрещён.
- Blind fallback запрещён.
- Reconciliation ограничена.
- Successful durable result переиспользуется.
- Financial settlement идемпотентен.

Exactly-once execution внешнего LLM Provider
не гарантируется без соответствующей
поддержки провайдера.

## 22. LangGraph Requirements

LangGraph поддерживает четыре сценария:

- Review Analysis.
- Summary Analysis.
- Competitor Analysis.
- Trend Analysis.

Graph Runtime должен обеспечивать:

- Versioned GraphState.
- Deterministic routing where possible.
- Structured Triage.
- Bounded parallel branches.
- Shared run budget.
- Shared run deadline.
- Cancellation.
- Persistent checkpoints.
- Fenced checkpoint writes.
- Bounded revision.

GraphState не содержит:

- API Keys.
- Database Sessions.
- Redis Clients.
- gRPC Channels.
- Provider Credentials.
- Неограниченные наборы отзывов.

Graph Runtime не является владельцем
authoritative Research Status.

## 23. Evidence Requirements

SemanticSearch возвращает
кандидатов для исследования.

Текст отзывов используется
после обязательной verification.

Verified review evidence содержит:

- Evidence ID.
- Run ID.
- Tenant ID.
- App ID.
- Review ID.
- Source Version.
- State Hash.
- Verified content.
- Verified timestamp.

Неподтверждённые отзывы
не используются как verified evidence.

Метрики содержат:

- Metric reference.
- App ID.
- Source RPC.
- Metric name.
- Value.
- Unit.
- Filters.
- Period.
- Data Version.

Результаты разных приложений
не смешиваются.

## 24. Answer Reviewer Requirements

Каждый аналитический ответ
проходит обязательную проверку.

Deterministic Evidence Guard проверяет:

- Existing evidence references.
- Run ownership.
- Tenant ownership.
- Citation integrity.
- Metric values.
- App identity.
- Period.
- Unit.
- Source provenance.

Answer Reviewer дополнительно
проверяет семантические выводы,
если сценарий требует LLM review.

Reviewer decisions:

- Approved.
- Needs revision.
- Rejected.

Максимум одна revision.

После revision обязательные проверки
выполняются повторно.

Непроверенный draft не возвращается
как успешный результат.

## 25. Analytical Accuracy

Не допускается:

- Придумывать app_id.
- Придумывать аналитические метрики.
- Использовать выдуманные citations.
- Подменять приложение в метрике.
- Подменять период анализа.
- Подменять единицу измерения.
- Выдавать semantic search sample
  за репрезентативную выборку.
- Выдавать собранные отзывы
  за всех пользователей приложения.
- Интерпретировать отсутствие данных
  как нулевой рейтинг.
- Маскировать dependency failure
  через NO_DATA.

Выводы должны содержать
существенные ограничения исследования.

## 26. Result Quality Requirements

FULL:

Все обязательные компоненты исследования
успешно выполнены.

PARTIAL:

Существует достаточная подтверждённая
часть результата.

NO_DATA:

Необходимые запросы выполнены успешно,
но достаточные данные отсутствуют.

CLARIFY:

Для корректного исследования
необходимо уточнение пользователя.

OUT_OF_SCOPE:

Запрос выходит за доступные
возможности аналитической платформы.

FAILED:

Корректный результат получить невозможно
из-за технической ошибки, ограничения
или нарушения обязательных проверок.

## 27. WatchRun Requirements

WatchRun использует
durable PostgreSQL event log.

Обязательные свойства:

- Ordered events.
- Unique sequence per run.
- Replay after after_seq.
- Reconnection.
- Terminal stream closure.
- Bounded event buffers.
- Slow consumer handling.
- Stream quotas.
- Tenant ownership validation.

LISTEN/NOTIFY используется
только как wakeup mechanism.

Потеря NOTIFY не приводит
к потере durable event.

Stream disconnect не отменяет Research Run.

Не допускается выделение постоянного
PostgreSQL connection на каждый stream.

## 28. Security Requirements

До допуска реальных пользовательских
исследований необходимо обеспечить:

- Trusted Backend boundary.
- Validated tenant/user context.
- Tenant ownership checks.
- PostgreSQL RLS.
- Least privilege database roles.
- Tenant-safe connection reuse.
- Tenant-scoped cache.
- Secret management.
- Internal service networking.
- Bounded request size.
- Bounded LLM context size.
- Bounded tool calls.
- Bounded spending.

API database role не должна использовать:

- Superuser.
- BYPASSRLS.
- Необоснованные owner privileges.

Прямой публичный доступ
к AI Service запрещён.

Остаточный риск модели доверенного
внутреннего периметра документируется
и принимается перед Production Release.

## 29. Prompt Injection Requirements

User query, review content
и внешние аналитические данные
являются недоверенными входными данными.

Они не могут:

- Изменять system instructions.
- Изменять tenant identity.
- Изменять user identity.
- Изменять budget.
- Разрешать произвольные tools.
- Изменять architecture policy.
- Запрашивать secrets.
- Обходить verification.

LLM-generated structured output
проходит schema validation.

Tool selection ограничивается
разрешённым набором операций.

## 30. Observability Requirements

Используются:

- Structlog.
- OpenTelemetry.
- Prometheus.
- LangSmith.

Обязательные категории метрик:

- API latency.
- API request status.
- Queue depth.
- Queue wait.
- Active runs.
- Worker utilization.
- Lease loss.
- Fence conflicts.
- Recovery operations.
- PostgreSQL pool wait.
- Analytics latency.
- Analytics failures.
- LLM latency.
- LLM calls.
- LLM token usage.
- LLM cost.
- Unknown operations.
- Reviewer decisions.
- WatchRun streams.

Run ID и Tenant ID
не используются как
высококардинальные Prometheus labels.

LangSmith используется
для наблюдения за LangGraph и Agents
с соблюдением data policy.

## 31. Failure Handling Requirements

Компоненты соблюдают:

    docs/architecture/failure-model.md

    docs/architecture/failure-test-matrix.md

Обязательные принципы:

- Bounded retries.
- Single retry owner.
- Scoped timeout.
- Shared run deadline.
- Controlled cancellation.
- Durable recovery.
- No blind LLM replay.
- Redis cache fail-open.
- Redis rate limiter fail-closed.

Каждый связанный FM scenario
должен иметь автоматизированный тест
либо обоснованное исключение.

## 32. Testing Strategy

### Unit Tests

Проверяют:

- Domain invariants.
- Pure business logic.
- Validation.
- Calculations.
- Policies.
- Mapping.

### Integration Tests

Проверяют:

- PostgreSQL.
- Redis.
- gRPC.
- Repository behavior.
- Transaction isolation.
- Real dependency interaction.

### Contract Tests

Проверяют:

- Protobuf schemas.
- Go/Python compatibility.
- Request and response semantics.

### End-to-End Tests

Проверяют полный Research lifecycle.

### Failure Tests

Проверяют отказы компонентов
согласно FM matrix.

### Security Tests

Проверяют:

- Tenant isolation.
- Unauthorized access.
- RLS.
- Prompt injection.
- Secret handling.

### Load Tests

Проверяют согласованные SLO
и capacity assumptions.

### Chaos Tests

Проверяют восстановление
после отказов процессов и зависимостей.

## 33. Test Environment Requirements

Тесты используют
изолированные окружения.

Не допускается:

- Удаление production data.
- Очистка основных development volumes.
- Использование production credentials.
- Неконтролируемые платные LLM calls.
- Зависимость Unit Tests
  от внешнего OpenRouter API.

Платные integration tests
запускаются явно и используют
ограниченный budget.

## 34. Local Quality Gate Requirements

GitHub Actions и удалённый CI/CD
не входят в текущий scope проекта.

Проверки выполняются локально
через Makefile.

Обязательные проверки:

- Poetry lock consistency.
- Protobuf compilation.
- Protobuf generation.
- Ruff lint.
- Ruff formatting.
- Mypy type checking.
- Architecture boundaries.
- Unit Tests.
- Integration Tests.
- Dependency security audit.
- Migration compatibility.
- Docker Image build.
- Docker Smoke Tests.

Быстрая проверка:

    make verify-fast

Полная проверка:

    make verify

Docker validation:

    make docker-smoke

Developer обязан предоставить
фактические результаты проверок.

Reviewer обязан проверить результаты
и повторить необходимые проверки.

Отсутствие GitHub Actions
не считается нарушением текущего
Definition of Done.

Локальные проверки не являются
автоматическим merge protection.

## 35. Documentation Requirements

Каждая задача обновляет
относящуюся к ней документацию.

При необходимости обновляются:

- README.
- Architecture documentation.
- ADR.
- Environment variables.
- Protobuf descriptions.
- Failure Test Matrix.
- Acceptance Matrix.
- Runbooks.

Новые архитектурные решения
не утверждаются самостоятельно
Developer Agent или Reviewer Agent.

## 36. MVP Readiness

Функциональный MVP считается готовым,
если реализованы и проверены:

- StartResearch.
- GetRun.
- CancelRun.
- WatchRun.
- Durable Research Queue.
- Scheduler.
- Worker Runtime.
- Sweeper Recovery.
- Tenant and Global Capacity.
- PostgreSQL RLS.
- Analytics V2 Client.
- Все девять Analytics RPC.
- Durable LLM Gateway.
- Per-run Budget.
- Global Rate Limiter.
- Review Pipeline.
- Summary Pipeline.
- Competitor Pipeline.
- Trend Pipeline.
- Evidence Verification.
- Answer Reviewer.
- Persistent Checkpoints.
- Atomic Finalization.

Все P0 requirements,
относящиеся к MVP,
должны иметь подтверждённую приёмку.

## 37. Production Readiness

Production Release требует
дополнительно подтвердить:

- Согласованные API SLO.
- Согласованные Research SLO.
- PostgreSQL capacity.
- Analytics capacity.
- OpenRouter quota.
- Global rate limits.
- Fairness under load.
- Worker recovery.
- WatchRun reconnect capacity.
- Backup and restore.
- Deployment rollback.
- Rolling update compatibility.
- Retention cleanup.
- Monitoring and alerts.
- Operational runbooks.
- Accepted production security policy.

Отдельно проверяется автоматическая
индексация новых Analytics reviews.

Ручной Backfill не должен оставаться
обязательным способом публикации
каждой новой партии отзывов.

## 38. Acceptance Evidence

Каждый выполненный requirement
должен иметь подтверждение:

- Test file.
- Test result.
- CI result.
- Load test report.
- Security review.
- Architecture review.
- Migration result.
- Operational verification.

Тип подтверждения зависит
от характера требования.

Статус PASSED нельзя устанавливать
без фактического выполнения проверки.

## 39. Exceptions Policy

Исключения из Definition of Done
должны быть документированы.

Исключение содержит:

- Requirement ID.
- Причину.
- Риск.
- Временную mitigation.
- Ответственного.
- Условия устранения.

Не допускается исключение,
позволяющее:

- Cross-tenant data leakage.
- Неконтролируемые платные вызовы.
- Потерю durable accepted runs.
- Stale Worker mutations.
- Заведомо недостоверные ответы.

## 40. Definition of Done

A-06 считается завершённой, если:

- Общий Definition of Done подготовлен.
- Критерии Task Ready определены.
- Критерии Component Ready определены.
- Критерии MVP Ready определены.
- Критерии Production Ready определены.
- Обязательные архитектурные инварианты описаны.
- Security gates определены.
- Testing requirements определены.
- Acceptance Matrix подготовлена.
- Требования связаны с задачами.
- Требования связаны с тестами или метриками.
- Developer и Reviewer используют единые правила.
- Документация согласована и сохранена в Git.

Связанный документ:

    acceptance-matrix.md
