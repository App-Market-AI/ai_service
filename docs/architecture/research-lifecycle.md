# AI Service V2 — Research Lifecycle

## 1. Document Information

- Project: AppMarketAI
- Service: ai_service
- Specification version: 1.1
- Task: A-02
- Status: Proposed

Документ определяет жизненный цикл исследования,
допустимые переходы и доменные инварианты.

## 2. Source of Truth

PostgreSQL является authoritative источником
состояния исследования.

LangGraph Checkpoint не определяет актуальный
статус исследования.

Redis не является Research Registry.

## 3. Research Status

Поддерживаются следующие состояния:

- accepted
- running
- succeeded
- failed
- cancelled

Терминальные состояния:

- succeeded
- failed
- cancelled

Терминальные состояния необратимы.

## 4. Research Result Kind

Для успешных исследований поддерживаются:

- full
- partial
- no_data
- out_of_scope
- clarify

ResultKind используется только при status=succeeded.

Отсутствие аналитических данных не является
технической ошибкой.

## 5. Research Error Code

Поддерживаются следующие доменные ошибки:

- budget_exhausted
- tool_limit_exhausted
- deadline_exceeded
- analytics_unavailable
- llm_unavailable
- llm_outcome_unknown
- worker_lost
- reviewer_rejected
- internal_error

ErrorCode используется при status=failed.

Окончательная совместимость кодов ошибок
с Protobuf утверждается в A-04 и C-01.

## 6. State Machine

```mermaid
stateDiagram-v2
    [*] --> ACCEPTED: StartResearch

    ACCEPTED --> RUNNING: Claim
    ACCEPTED --> CANCELLED: Cancel
    ACCEPTED --> FAILED: Expire

    RUNNING --> SUCCEEDED: Complete
    RUNNING --> FAILED: Fail
    RUNNING --> FAILED: Expire
    RUNNING --> CANCELLED: Cancel
    RUNNING --> ACCEPTED: Recover

    SUCCEEDED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

Все переходы, отсутствующие в State Machine,
запрещены.

Heartbeat не является переходом статуса.

Повторный CancelRun терминального исследования
не является новым переходом.

## 7. Transition Rules

| Current | Target | Reason |
|---|---|---|
| accepted | running | claim |
| accepted | cancelled | cancel |
| accepted | failed | expire |
| running | succeeded | complete |
| running | failed | fail |
| running | failed | expire |
| running | cancelled | cancel |
| running | accepted | recover |

## 8. Status Invariants

### ACCEPTED

- result_kind IS NULL
- error_code IS NULL
- worker_id IS NULL
- lease_until IS NULL
- finished_at IS NULL

Исследование находится в очереди.

После recovery attempt и fence могут сохранять
значения предыдущего захвата.

### RUNNING

- result_kind IS NULL
- error_code IS NULL
- worker_id IS NOT NULL
- lease_until IS NOT NULL
- finished_at IS NULL
- attempt > 0
- fence > 0

Исследование занимает активную capacity.

### SUCCEEDED

- result_kind IS NOT NULL
- error_code IS NULL
- worker_id IS NULL
- lease_until IS NULL
- finished_at IS NOT NULL

Успешный результат сохранён в PostgreSQL.

### FAILED

- result_kind IS NULL
- error_code IS NOT NULL
- worker_id IS NULL
- lease_until IS NULL
- finished_at IS NOT NULL

Причина завершения сохранена в PostgreSQL.

### CANCELLED

- result_kind IS NULL
- error_code IS NULL
- worker_id IS NULL
- lease_until IS NULL
- finished_at IS NOT NULL

Отмена сохранена в PostgreSQL.

## 9. Idempotency

StartResearch принимает request_id,
сформированный Backend Service.

Уникальность обеспечивается по:

    tenant_id + request_id

Для сравнения запросов используется
canonical request hash.

Одинаковые request_id и payload возвращают
существующее исследование.

Одинаковый request_id с изменённым payload
приводит к ошибке.

Проверка существующего запроса выполняется
до отказа по заполненности очереди.

Эффективные серверные limits фиксируются
при создании исследования.

Изменение серверной конфигурации не должно
нарушать идемпотентность ранее принятого запроса.

## 10. Durable Acceptance

StartResearch выполняет одну транзакцию:

1. Validate request.
2. Check idempotency.
3. Check admission.
4. Create research.
5. Initialize budget.
6. Update capacity.
7. Append accepted event.
8. Commit.

Ответ ACCEPTED возвращается после COMMIT.

Ошибка ответа gRPC после COMMIT не удаляет
созданное исследование.

Backend повторяет запрос с тем же request_id.

## 11. Claim

Worker получает локальный execution slot
до попытки Claim.

Claim выполняется транзакционно.

После успешного Claim:

- status = running
- attempt увеличивается на 1
- fence увеличивается на 1
- worker_id устанавливается
- lease_until устанавливается
- pending capacity уменьшается
- active capacity увеличивается
- создаётся событие run_started

Worker запускает исследование только
после успешного COMMIT.

## 12. Attempt

Attempt — количество успешных захватов
исследования Worker.

Начальное значение:

    attempt = 0

Предлагаемое максимальное количество:

    max_attempts = 3

Attempt увеличивается только в Claim.

Recovery не увеличивает Attempt.

## 13. Fencing Token

Fence является монотонно возрастающим
номером владения исследованием.

Начальное значение:

    fence = 0

Каждый успешный Claim увеличивает Fence.

Fence защищает PostgreSQL от записей
устаревших Worker.

Fence не предотвращает самостоятельно
выполнение внешних сетевых запросов.

Безопасность LLM side effects дополнительно
обеспечивается durable operation ledger.

## 14. Lease

Lease определяет срок владения исследованием.

Предлагаемые параметры:

    lease_seconds = 60
    heartbeat_seconds = 15
    sweeper_interval_seconds = 10

Worker продлевает Lease отдельной задачей
Heartbeat.

Истёкший Lease нельзя продлить обычным
Heartbeat.

## 15. Worker Ownership

Обычные worker-owned записи требуют:

- status = running
- correct worker_id
- correct fence
- lease_until > database current time
- deadline_at > database current time

Проверка ownership и изменение состояния
выполняются атомарно.

Для связанных записей Evidence, Checkpoints
и LLM Operations применяется транзакционная
защита от stale Worker.

Проверки, выполняемые только в памяти,
не заменяют PostgreSQL fencing.

Терминализация просроченного исследования
выполняется отдельной защищённой операцией.

## 16. Recovery

Предлагаемая модель:

AI Sweeper обнаруживает исследование
с истёкшим Lease.

Перед восстановлением проверяются:

- актуальный статус
- Lease
- Deadline
- Cancellation
- Attempt
- Durable LLM Operations
- Checkpoint compatibility

Восстанавливаемое исследование:

    running -> accepted

При этом:

- worker_id очищается
- lease_until очищается
- attempt сохраняется
- fence сохраняется
- active capacity уменьшается
- pending capacity увеличивается
- создаётся recovery event

Следующий Claim увеличивает Attempt и Fence.

Если восстановление невозможно,
исследование терминализируется.

Окончательная модель восстановления
утверждается в A-04.

## 17. Cancellation

### Accepted Research

    accepted -> cancelled

Переход выполняется атомарно.

Pending capacity уменьшается.

### Running Research

CancelRun сохраняет cancel request.

Worker обнаруживает запрос отмены
и прекращает выполнение.

После остановки:

    running -> cancelled

Active capacity уменьшается при финализации.

Если Worker недоступен, отмену завершает
предусмотренный механизм восстановления.

Отмена локального HTTP-запроса не гарантирует
отмену операции на стороне LLM Provider.

Неопределённые расходы остаются учтёнными
или зарезервированными.

### Terminal Research

Повторная отмена возвращает актуальный
терминальный статус.

Состояние исследования не изменяется.

## 18. Deadline

Deadline устанавливается при создании run.

Время ожидания в очереди входит в общий
deadline исследования.

Предлагаемый default:

    deadline_seconds = 120

После истечения deadline новые аналитические
и LLM-операции не запускаются.

Просроченное исследование завершается:

    status = failed
    error_code = deadline_exceeded

Техническое завершение может произойти
позже deadline на время обнаружения и обработки.

## 19. Capacity Invariants

Предлагаемая модель capacity:

    outstanding_runs = pending_runs + active_runs

Все capacity counters неотрицательны.

| Operation | Pending | Active |
|---|---|---|
| StartResearch | +1 | 0 |
| Claim | -1 | +1 |
| Recover | +1 | -1 |
| Cancel Accepted | -1 | 0 |
| Expire Accepted | -1 | 0 |
| Complete Running | 0 | -1 |
| Fail Running | 0 | -1 |
| Expire Running | 0 | -1 |
| Cancel Running | 0 | -1 |

Capacity изменяется в одной транзакции
с соответствующим переходом статуса.

Recovery ранее принятого исследования
не проходит обычный admission новых runs.

Существующая схема ai_tenant_slots
будет согласована с целевой capacity model
в A-04 и D-03.

## 20. Atomic Finalization

Терминальный переход включает:

- проверку допустимости перехода
- проверку ownership или recovery authority
- terminal status
- result_kind или error_code
- answer, если применимо
- usage
- warnings
- finished_at
- terminal event
- capacity release

Все изменения фиксируются атомарно.

Повторная финализация не изменяет
терминальный результат.

Поздняя reconciliation LLM-операций
может уточнять финансовый учёт,
но не изменяет терминальный статус
или сохранённый аналитический ответ.

## 21. Events

Каждый значимый переход состояния
сопровождается durable event.

Предлагаемые события:

- run_accepted
- run_started
- run_recovered
- cancel_requested
- run_finished

События хранятся в PostgreSQL.

Каждое событие имеет последовательный
seq внутри исследования.

## 22. Domain Implementation

Чистая доменная логика находится в:

    src/domain/research/enums.py
    src/domain/research/exceptions.py
    src/domain/research/state_machine.py

Domain Layer не зависит от PostgreSQL,
SQLAlchemy, Redis, gRPC и LangGraph.

State Machine проверяет допустимость
переходов и соответствие result_kind/error_code.

Транзакционная защита, timestamps,
capacity и fencing реализуются
на последующих этапах.

## 23. Related Tasks

- D-01: Domain Models.
- D-02: Research Runs Migration.
- D-03: Capacity Registry.
- D-04: Budgets and Events.
- D-06: StartResearch.
- E-03: Claim.
- E-04: Lease and Heartbeat.
- E-05: Recovery.
- F-04: Atomic Finalization.
- F-05: Cancellation.
- H-08: LLM Reconciliation.
- K-01: Event Repository.
- K-02: GetRun.
- K-03: WatchRun.

## 24. Definition of Done

- Research statuses определены.
- Result kinds определены.
- Domain error codes определены.
- State Machine реализована.
- Терминальные инварианты определены.
- Разрешённые переходы проверены.
- Запрещённые переходы проверены.
- Recovery policy описана.
- Cancellation policy описана.
- Deadline policy описана.
- Capacity transitions описаны.
- Domain Unit Tests успешно проходят.
- Архитектурные проверки успешно проходят.
