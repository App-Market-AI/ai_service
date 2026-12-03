# AI Service V2 — Failure Model

## 1. Document Information

- Project: AppMarketAI
- Service: ai_service
- Specification version: 1.1
- Task: A-05
- Status: Proposed

Документ определяет поведение AI Service
при отказах инфраструктуры, внешних зависимостей
и внутренних компонентов.

Все предварительные параметры должны
соответствовать согласованным ADR.

## 2. Objectives

Failure Model обеспечивает:

- Сохранность принятых исследований.
- Контролируемое восстановление.
- Ограниченное количество повторов.
- Защиту от stale Worker.
- Защиту от повторной оплаты LLM.
- Корректную обработку cancellation.
- Соблюдение deadlines.
- Согласованность capacity.
- Изоляцию tenants.
- Достоверность аналитических результатов.

## 3. Source of Truth

PostgreSQL является authoritative источником:

- Research Status.
- Research Result.
- Research Ownership.
- Lease.
- Fence.
- Capacity.
- Budget.
- Durable LLM Operations.
- Run Events.

Redis, GraphState и Checkpoints
не заменяют Research Registry.

При отсутствии доступа к PostgreSQL
Worker не может предполагать,
что его ownership продолжает действовать.

## 4. Error Classification

Ошибки разделяются на категории:

### Validation Error

Некорректный пользовательский запрос.

Примеры:

- Empty query.
- Invalid identity.
- Invalid request_id.
- Invalid limits.

Действие:

    Reject request before research creation.

Retry:

    Not allowed without request correction.

### Business Outcome

Корректный результат бизнес-операции.

Примеры:

- No analytical data.
- Ambiguous application name.
- Unsupported research intent.

Возможные результаты:

- NO_DATA.
- CLARIFY.
- OUT_OF_SCOPE.

Business Outcome не является
инфраструктурной ошибкой.

### Capacity Error

Исчерпана доступная ёмкость.

Примеры:

- Tenant queue full.
- Global queue full.
- Provider quota exhausted.
- Research budget exhausted.

Действие зависит от уровня возникновения.

### Transient Error

Временная ошибка зависимости.

Примеры:

- Analytics UNAVAILABLE.
- PostgreSQL serialization failure.
- Подтверждённый provider rate limit.

Retry разрешён только согласно policy.

### Permanent Error

Ошибка, которую повторение
не может исправить.

Примеры:

- Invalid request.
- Invalid provider credentials.
- Unsupported contract.
- Forbidden operation.

Автоматический retry запрещён.

### Unknown Outcome

Невозможно установить результат
потенциально выполненной внешней операции.

Особенно важно для платных LLM-вызовов.

Автоматическое повторение запрещено.

### Ownership Lost

Worker больше не владеет исследованием.

Worker прекращает выполнение
и не выполняет обычную финализацию.

### Integrity Error

Нарушение целостности данных.

Примеры:

- Invalid checkpoint.
- Foreign tenant evidence.
- Incorrect metric reference.
- Unsupported answer claim.

Недостоверные результаты
не возвращаются пользователю.

## 5. Deadline Model

Каждый Research Run имеет:

    deadline_at

Deadline устанавливается при создании run.

Время ожидания в очереди входит
в общий deadline исследования.

Предлагаемый default:

    120 seconds

Каждая внешняя операция получает
ограниченный effective timeout:

    min(
        operation_timeout,
        remaining_run_time
    )

Timeout включает необходимые ожидания:

- Semaphore.
- Rate Limiter.
- Network execution.
- Retry backoff.

После истечения deadline:

- Новые аналитические операции запрещены.
- Новые LLM-операции запрещены.
- Worker прекращает выполнение.
- Run терминализируется согласно lifecycle policy.

Техническая терминализация может произойти
после deadline из-за времени обнаружения отказа.

## 6. PostgreSQL Failures

### 6.1. Connection Unavailable Before StartResearch

Если PostgreSQL недоступен до создания run:

    gRPC UNAVAILABLE

AI API не возвращает ACCEPTED.

Backend может повторить StartResearch
с тем же request_id и payload.

### 6.2. Transaction Rollback

Если произошла ошибка до COMMIT:

- Research creation откатывается.
- Budget initialization откатывается.
- Capacity changes откатываются.
- Run event откатывается.

Частично созданный run недопустим.

### 6.3. Unknown Commit Outcome

Возможная последовательность:

    PostgreSQL COMMIT
        ->
    Network failure
        ->
    Backend receives timeout

Backend не может определить,
было ли исследование создано.

Повтор выполняется с тем же request_id.

AI API возвращает существующий run,
если payload совпадает.

Новый run не создаётся.

### 6.4. PostgreSQL Failure During Heartbeat

Если Worker не может обновить lease:

1. Не начинать новые внешние операции.
2. Проверить безопасный остаток lease.
3. Прекратить выполнение при невозможности
   подтвердить ownership.
4. Не выполнять stale finalization.

Операции с потенциальной оплатой
сохраняют durable reservation.

### 6.5. Deadlock and Serialization Failure

Допускается ограниченный повтор
всей PostgreSQL transaction.

Retry разрешён только если:

- Ошибка классифицирована как retryable.
- Транзакция откатилась.
- Внешние side effects не выполнялись.
- Deadline позволяет повторение.

Повторный COMMIT без проверки состояния
не является универсальной retry strategy.

### 6.6. PostgreSQL Recovery

После восстановления PostgreSQL:

- API восстанавливает readiness.
- Worker продолжает polling.
- Sweeper проверяет expired runs.
- Durable operations восстанавливаются.
- Capacity проверяется на согласованность.

## 7. Redis Failures

Redis используется для:

- Analytics Cache.
- Cache singleflight.
- Global LLM Rate Limiter.

Разные компоненты используют
разную failure policy.

### 7.1. Analytics Cache Failure

Policy:

    FAIL_OPEN

При недоступности Redis Cache:

- Cache read пропускается.
- Cache write пропускается.
- Выполняется обычный Analytics RPC.

Analytics bulkhead, circuit breaker
и timeout сохраняются.

### 7.2. Singleflight Failure

При недоступности distributed singleflight:

- Не блокировать аналитический запрос бесконечно.
- Использовать ограниченный локальный механизм,
  если он предусмотрен.
- Сохранять Analytics concurrency limits.

Singleflight не является механизмом
authoritative correctness.

### 7.3. Global LLM Rate Limiter Failure

Policy:

    FAIL_CLOSED

Если невозможно получить разрешение
глобального RPM/TPM limiter:

- Новый платный LLM-вызов не отправляется.
- Неиспользованный budget reservation
  безопасно освобождается.
- Операция может завершиться ошибкой
  либо ожидать восстановления в пределах deadline.

Локальный limiter не заменяет global limiter.

## 8. Analytics Service Failures

### 8.1. Retry Policy

Разрешён один дополнительный attempt
при gRPC UNAVAILABLE.

Все попытки входят в общий logical timeout.

Предлагаемый timeout:

    3 seconds

Параметры окончательно согласовываются
при реализации G-06.

### 8.2. Error Mapping

| gRPC Status | Retry | Meaning |
|---|---|---|
| UNAVAILABLE | Once | Temporary dependency failure |
| DEADLINE_EXCEEDED | No | RPC timeout |
| RESOURCE_EXHAUSTED | No | Dependency capacity exceeded |
| INVALID_ARGUMENT | No | Invalid request |
| PERMISSION_DENIED | No | Access denied |
| UNAUTHENTICATED | No | Invalid service context |
| NOT_FOUND | No | Operation-specific missing resource |
| CANCELLED | No | Operation cancellation |
| INTERNAL | No by default | Internal dependency error |
| UNKNOWN | No by default | Unclassified dependency error |

NOT_FOUND интерпретируется
согласно контракту конкретного RPC.

Не любой NOT_FOUND означает
отсутствие аналитических данных.

### 8.3. Empty Analytics Result

Успешный пустой результат не является
dependency failure.

Примеры:

    SemanticSearch.hits = []

    GetAppReviewSummary.has_data = false

    GetAppReviewTrend.has_data = false

Result Quality Policy определяет,
достаточно ли других подтверждённых данных.

### 8.4. Partial Analytics Failure

При частичном отказе исследования:

- Успешные подтверждённые данные сохраняются.
- Неуспешные ветки отмечаются warnings.
- Недостающие значения не выдумываются.
- PARTIAL разрешён только при достаточном
  подтверждённом результате.

### 8.5. Malformed Analytics Response

Некорректный ответ Analytics:

- Не передаётся LLM как trusted data.
- Не сохраняется как verified evidence.
- Регистрируется как contract или integrity error.

Недопустимые метрики исключаются
из дальнейшего анализа.

### 8.6. Circuit Breaker

Состояния:

- CLOSED.
- OPEN.
- HALF_OPEN.

Предварительные параметры:

    window_size = 20
    failure_threshold = 0.5
    open_seconds = 15

Дополнительно определяется minimum sample size.

Business outcomes, invalid arguments
и обычная client cancellation не должны
автоматически открывать breaker.

### 8.7. Bulkhead

Количество одновременных Analytics RPC
ограничивается отдельным semaphore.

Ожидание semaphore ограничивается
logical call timeout и run deadline.

## 9. LLM Provider Failures

Все LLM-операции выполняются
через Durable LLM Gateway.

Прямой retry из LangGraph node запрещён.

### 9.1. Provider Rate Limit

При подтверждённом безопасном 429:

- Учитывается Retry-After.
- Проверяется remaining deadline.
- Проверяется remaining budget.
- Проверяется global RPM/TPM quota.
- Проверяется maximum attempt count.

Повтор разрешён только
по единой retry policy.

### 9.2. Invalid Provider Credentials

Provider authentication failure
считается permanent error.

Автоматический retry с теми же credentials
не выполняется.

Создаётся operational alert.

Секреты не включаются в error response.

### 9.3. Provider 5xx

HTTP 5xx сам по себе не гарантирует,
что операция не выполнялась и не оплачивалась.

Gateway классифицирует исход
по доступным provider guarantees.

При отсутствии достаточной информации:

    UNKNOWN

### 9.4. Connection Failure Before Dispatch

Если доказано, что запрос
не мог быть отправлен:

- Операция классифицируется как safe failure.
- Неиспользованный резерв освобождается.
- Retry возможен согласно policy.

Нельзя автоматически считать любую
connection error подтверждением
отсутствия внешнего side effect.

### 9.5. Ambiguous Timeout

Если запрос мог быть отправлен,
но подтверждённый результат отсутствует:

    operation_status = unknown

Budget reservation переносится
в unknown exposure.

Автоматический retry запрещён.

Автоматический fallback запрещён.

### 9.6. Provider Success Before Settlement

Возможная последовательность:

    Provider executed request
        ->
    Response received
        ->
    Worker crashed before PostgreSQL settlement

При восстановлении нельзя считать
операцию безопасной для повторения.

Durable in_progress operation
рассматривается как потенциально исполненная.

### 9.7. Invalid Structured Output

Если provider успешно ответил,
но результат не соответствует schema:

- Фактический usage сохраняется.
- Результат не используется как valid output.
- Допускается отдельная budgeted repair operation,
  если это разрешено policy.
- Repair учитывается как новая LLM operation.

Если исправление не удалось,
применяется Result Quality Policy.

### 9.8. Reconciliation

Если provider поддерживает
подтверждение исхода операции:

- Выполняется bounded reconciliation.
- Settlement выполняется идемпотентно.

Если исход установить невозможно:

- Unknown exposure сохраняется.
- Run терминализируется согласно policy.
- Возможен llm_outcome_unknown.
- PARTIAL допустим при достаточных
  подтверждённых данных.

Позднее уточнение финансового ledger
не изменяет сохранённый аналитический ответ.

### 9.9. Provider Fallback

Fallback допускается только при:

- Подтверждённо безопасном исходе.
- Разрешённой fallback model.
- Доступном budget.
- Доступной provider quota.
- Действующем deadline.
- Актуальной ownership.

Fallback после UNKNOWN запрещён.

## 10. Worker Failures

### 10.1. Crash Before Claim Commit

Claim transaction откатывается.

Research остаётся доступным для Scheduler.

### 10.2. Crash After Claim Commit

Research находится в running.

После истечения lease предусмотренный
recovery mechanism проверяет:

- Current status.
- Deadline.
- Cancellation.
- Attempt limit.
- Unknown LLM operations.
- Checkpoint compatibility.

Восстанавливаемый run возвращается
в accepted согласно ADR-007.

### 10.3. Lease Lost

Если heartbeat не подтверждает ownership:

- Worker прекращает новые операции.
- Локальные tasks отменяются.
- Обычные worker-owned writes запрещены.
- Finalization от stale Worker запрещена.

Worker не записывает FAILED
только потому, что потерял lease.

### 10.4. Stale Worker Write

Обычная запись Worker требует:

- Valid run_id.
- Current status=running.
- Correct worker_id.
- Correct fence.
- Non-expired lease.
- Non-expired deadline.

Проверка и запись атомарны.

### 10.5. Worker Shutdown

При SIGTERM:

- Прекращаются новые claims.
- Worker переходит в draining.
- Активным операциям предоставляется
  ограниченный grace period.
- После grace period локальное исполнение
  может быть остановлено.

Lease не освобождается небезопасно,
если внешняя операция может продолжаться.

### 10.6. Attempts Exhausted

Если после отказа Worker
восстановление невозможно из-за max_attempts:

    status = failed
    error_code = worker_lost

Если deadline уже истёк,
применяется deadline policy.

## 11. Sweeper Failures

Sweeper отвечает за recovery,
expiration и предусмотренную терминализацию.

### 11.1. Leadership Lost

При потере leadership connection:

- Sweeper прекращает новые sweep operations.
- Следующая реплика может получить leadership.
- Каждая recovery transaction дополнительно
  защищена row locks и status checks.

Leadership не заменяет SQL correctness.

### 11.2. Concurrent Sweeper Operations

Даже при ошибочном одновременном запуске
нескольких Sweeper нельзя допускать:

- Double capacity release.
- Double recovery.
- Duplicate terminal events.
- Requeue terminal runs.

### 11.3. Sweep Transaction Failure

Незавершённая транзакция откатывается.

Повторная sweep iteration
заново проверяет актуальное состояние.

### 11.4. Sweeper Unavailable

Если Sweeper недоступен:

- Accepted runs остаются durable.
- Expired running runs могут ожидать recovery.
- Recovery latency увеличивается.
- Создаётся operational alert.

Второй независимый recovery mechanism
не включается автоматически.

## 12. LangGraph and Checkpoint Failures

### 12.1. Missing Checkpoint

Если run ещё не выполнялся,
разрешается начать исполнение.

Если run уже выполнялся,
необходимо проверить durable operation ledger.

Отсутствие checkpoint не разрешает
слепой повтор платных операций.

### 12.2. Corrupted Checkpoint

Повреждённый checkpoint:

- Не используется.
- Регистрируется как integrity error.
- Не приводит к неконтролируемому повтору LLM.

### 12.3. Incompatible Graph Version

Если graph_version не поддерживается:

- Используется предусмотренная compatibility policy.
- Либо применяется согласованная migration.
- Либо run безопасно терминализируется.

Нельзя автоматически запускать старый state
на несовместимом новом graph.

### 12.4. Parallel Branch Failure

При отказе отдельной ветки:

- Другие ветки могут продолжать выполнение.
- Shared budget и deadline сохраняются.
- Результаты разных приложений не смешиваются.
- PARTIAL определяется Result Quality Policy.

### 12.5. Stale Checkpoint Write

Checkpoint persistence защищается
ownership и fencing внутри транзакции.

Предварительная проверка lease
не является достаточной защитой.

## 13. Evidence Failures

SemanticSearch возвращает кандидатов,
а не окончательно подтверждённый контекст.

Состояния Batch Verification:

| State | Action |
|---|---|
| PUBLISHED | Eligible for verified context |
| STALE | Exclude outdated version |
| DELETED | Exclude deleted source |
| FORBIDDEN | Exclude and apply access policy |
| NOT_FOUND | Exclude missing evidence |

Дополнительные проверки:

- Matching app_id.
- Matching review_id.
- Matching expected version.
- Correct tenant and run association.
- Valid content.
- Source integrity.

Невалидный evidence не используется.

NO_DATA возвращается только если
необходимые запросы выполнены успешно,
но подтверждённых данных недостаточно.

Ошибка Batch Verification не равна NO_DATA.

## 14. Answer Reviewer Failures

Если ответ содержит:

- Invalid evidence reference.
- Incorrect citation.
- Fabricated metric.
- Wrong application.
- Wrong period.
- Unsupported conclusion.

Ответ отклоняется.

Предлагается максимум одна revision.

После revision обязательные проверки
выполняются повторно.

При повторном отказе:

- Допускается безопасный deterministic result,
  если он достаточен и проходит проверки.
- Либо допустимый PARTIAL.
- Либо FAILED с reviewer_rejected.

Непроверенный draft не возвращается
в качестве успешного ответа.

## 15. API Failures

### 15.1. API Crash After StartResearch

Research сохраняется в PostgreSQL.

Backend повторяет StartResearch
с тем же request_id.

### 15.2. API Connection Lost

Разрыв gRPC connection сам по себе
не отменяет durable research.

### 15.3. Invalid Identity

Невалидный формат identity
отклоняется на API boundary.

Foreign run access:

    NOT_FOUND

Данная policy не заменяет
сетевую service authentication.

### 15.4. Admission Rejection

При исчерпании разрешённой capacity:

    RESOURCE_EXHAUSTED

Повтор уже принятого idempotent request
проверяется до admission rejection.

## 16. Cancellation

### Accepted Run

Accepted run отменяется транзакционно.

Pending capacity освобождается один раз.

### Running Run

CancelRun сохраняет cancel request.

Worker обнаруживает отмену и прекращает
выполнение согласно cancellation policy.

Если Worker недоступен,
отмену обрабатывает Sweeper.

Потенциально оплаченные внешние операции
остаются в durable financial ledger.

### Terminal Run

Повторная отмена не меняет
терминальное состояние.

### Cancellation Race

Cancel, recovery и finalization
сериализуются транзакционно.

Итог определяется согласованной
lifecycle policy.

## 17. WatchRun Failures

### 17.1. Connection Lost

Backend переподключается с after_seq.

Research продолжает выполняться.

### 17.2. Lost Notification

LISTEN/NOTIFY не является
authoritative event storage.

При потерянном NOTIFY
используется durable replay или polling.

### 17.3. Slow Consumer

При превышении streaming limits:

- Stream закрывается контролируемо.
- Worker не блокируется.
- Backend может продолжить replay.

### 17.4. Terminal Event

После доставки terminal event
stream завершается.

Повторная подписка после последнего
terminal seq не зависает.

### 17.5. Expired Event History

Если необходимые события удалены
retention policy:

- Возвращается предусмотренная contract error.
- Клиент может получить актуальный GetRun,
  если результат ещё существует.

## 18. Retry Ownership

Каждая операция имеет
единственного владельца retry policy.

| Operation | Retry Owner |
|---|---|
| StartResearch client request | Backend |
| PostgreSQL transaction | Transaction execution layer |
| Analytics RPC | Analytics Client |
| LLM provider request | LLM Gateway |
| Research recovery | Sweeper |
| WatchRun reconnect | Backend |

Независимые retry loops
не должны перемножать количество попыток.

Не допускается автоматическое повторение
всего Research Run после каждой ошибки агента.

## 19. Timeout Configuration

Предварительные параметры:

| Operation | Timeout |
|---|---|
| Analytics logical RPC | 3 seconds |
| PostgreSQL critical statement | 2 seconds |
| Redis Cache | 50 milliseconds |
| LLM request T1 | 60 seconds |
| Reconciliation T2 | 90 seconds |
| Research deadline | 120 seconds |
| Worker lease | 60 seconds |
| Heartbeat interval | 15 seconds |
| Sweeper interval | 10 seconds |
| Graceful shutdown | 30 seconds |

T1 и T2 являются верхними ограничениями,
а не дополнительным временем сверх run deadline.

Параметры должны уточняться
по реальным измерениям.

## 20. Observability

Необходимо измерять:

- Research failures.
- Research deadlines.
- Analytics RPC failures.
- Analytics breaker state.
- Analytics retry attempts.
- PostgreSQL transaction failures.
- PostgreSQL pool wait.
- Redis failures.
- LLM unknown operations.
- Unknown reserved cost.
- LLM retry attempts.
- Lease losses.
- Fence conflicts.
- Sweeper leadership.
- Recovery operations.
- Checkpoint failures.
- Reviewer rejections.
- WatchRun reconnects.
- Slow stream disconnects.

Run ID и tenant ID используются
в логах и tracing, но не как
высококардинальные Prometheus labels.

## 21. Fault Test Matrix

Аварийные сценарии описаны в:

    failure-test-matrix.md

Каждый сценарий связывается
с будущей implementation task.

Документирование теста не означает,
что автоматизированный fault test
уже реализован.

## 22. Definition of Done

- Error categories defined.
- PostgreSQL failure policy defined.
- Redis failure policy defined.
- Analytics failure policy defined.
- LLM failure policy defined.
- Worker failure policy defined.
- Sweeper failure policy defined.
- Checkpoint failure policy defined.
- Evidence failure policy defined.
- Reviewer failure policy defined.
- Cancellation policy defined.
- API failure policy defined.
- WatchRun failure policy defined.
- Retry ownership defined.
- Timeout policy defined.
- Fault test matrix prepared.
- Observability requirements defined.
- Related ADR conflicts documented.
