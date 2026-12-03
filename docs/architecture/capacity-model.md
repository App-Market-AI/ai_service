# AI Service V2 — Capacity Model and SLO

## 1. Document Information

- Project: AppMarketAI
- Service: ai_service
- Specification version: 1.1
- Task: A-03
- Status: Proposed

Все значения являются расчётными целями и допущениями,
если отдельно не указано, что они подтверждены измерениями.

## 2. Objectives

Capacity Model определяет:

- Целевые характеристики производительности.
- Количество одновременно выполняемых исследований.
- Необходимое количество Worker.
- Нагрузку на PostgreSQL.
- Нагрузку на Analytics Service.
- Нагрузку на LLM Provider.
- Стоимость исследований.
- Ограничения очереди.
- Принципы горизонтального масштабирования.

## 3. Research Profiles

| Profile | Research RPS |
|---|---:|
| Development | 0.1 |
| Small | 0.2 |
| Normal | 1 |
| Peak | 5 |
| High Load | 10 |
| Extreme | 20 |

API RPS не равен Research RPS.

## 4. API Load Profile

Предлагаемый синтетический профиль:

| RPC | RPS |
|---|---:|
| StartResearch | 5 |
| GetRun | 285 |
| CancelRun | 5 |
| WatchRun connections | 5 |
| Total | 300 |

Количество активных streaming connections
измеряется отдельно.

## 5. Research Mix

| Scenario | Share | Execution Seconds | LLM Calls | Analytics Calls |
|---|---:|---:|---:|---:|
| Summary | 0.30 | 5 | 1 | 2 |
| Review | 0.40 | 25 | 4 | 4 |
| Trend | 0.15 | 10 | 2 | 2 |
| Competitor | 0.15 | 40 | 5 | 11 |

Weighted averages:

- Execution time: 19 seconds.
- LLM calls: 2.95.
- Analytics calls: 4.15.

Значения уточняются после реализации графа.

## 6. API SLO

| Metric | Target |
|---|---:|
| StartResearch p50 | 20 ms |
| StartResearch p95 | 50 ms |
| StartResearch p99 | 150 ms |
| GetRun p95 | 20 ms |
| CancelRun p95 | 50 ms |
| API RPS per 2 vCPU | 300 |
| Concurrent WatchRun streams | 2000 |
| Availability | 99.9% |

Latency измеряется на определённом профиле нагрузки.

Необходимо отдельно учитывать:

- Success responses.
- Admission rejections.
- Dependency errors.
- Client cancellations.
- Deadline exceeded responses.

Быстрые ошибки не должны искусственно улучшать
показатели успешных запросов.

## 7. Worker SLO

- CPU allocation: 2 vCPU.
- Memory limit: 2 GiB.
- Max concurrent researches: 50.
- Target slot utilization: 0.7.
- Target CPU utilization: below 70%.
- Queue wait p95 with available capacity: 1 second.
- Internal execution overhead p95: 300 ms.
- Default research deadline: 120 seconds.

Slot utilization и CPU utilization
являются разными метриками.

## 8. Research SLO

| Scenario | p50 | p95 |
|---|---:|---:|
| Summary | 5 sec | 15 sec |
| Review | 25 sec | 60 sec |
| Trend | 10 sec | 30 sec |
| Competitor | 40 sec | 90 sec |

Run deadline включает ожидание в очереди.

## 9. Reliability Objectives

- No lost acknowledged researches within
  the agreed durability failure model.
- No duplicate researches for identical idempotent requests.
- No duplicate terminal results.
- No successful stale worker mutations.
- No cross-tenant access.
- No paid calls bypassing budget reservation.
- No paid calls bypassing global rate limiting.
- No blind replay of unknown paid operations.

Lease recovery detection target:

    60 seconds lease + 10 seconds sweeper interval.

Цель применяется при доступной PostgreSQL,
работающем Sweeper и достаточной ёмкости обработки.

## 10. Worker Capacity

Little's Law:

    active_runs = research_rps * average_execution_seconds

Required worker replicas:

    ceil(
        active_runs /
        (worker_max_active_runs * target_utilization)
    )

Для positive research traffic:

- Worker max active runs: 50.
- Target slot utilization: 0.7.
- Effective planning capacity: 35.

| Research RPS | Active Runs | Workers |
|---:|---:|---:|
| 0.1 | 1.9 | 1 |
| 1 | 19 | 1 |
| 5 | 95 | 3 |
| 10 | 190 | 6 |
| 20 | 380 | 11 |

Результат не учитывает более строгие ограничения
внешних зависимостей и локальных bulkhead.

## 11. Worker Bulkheads

Предлагаемые initial limits:

- Active research runs per worker: 50.
- Analytics calls per worker: 20.
- LLM calls per worker: 10.
- Parallel competitor branches per run: 3.

Локальные bulkhead не заменяют global limits.

## 12. Analytics Capacity

Average Analytics calls per run:

    4.15

Estimated Analytics RPS:

    research_rps * average_analytics_calls

Planning factor:

    1.25

При research_rps=5:

    base_analytics_rps = 20.75
    planned_analytics_rps = 25.9375

Коэффициент является допущением
и должен уточняться нагрузочными тестами.

AI Service использует Analytics только через gRPC.

Cache hit rate не учитывается
в основной модели пропускной способности.

## 13. Analytics Cache

Предлагаемые TTL:

| RPC | TTL |
|---|---:|
| SearchApps | 300 sec |
| GetAppDetails | 300 sec |
| SearchAppsByCategory | 300 sec |
| FindCompetitorApps | 60 sec |
| GetAppReviewSummary | 60 sec |
| GetAppReviewTrend | 60 sec |
| SemanticSearch | 30 sec |
| GetPublishedReview | No cache for verification |
| BatchGetPublishedReviews | No cache for verification |

Cache keys tenant-scoped.

Data version является версией результата,
а не механизмом автоматической инвалидации.

Redis Cache unavailable:

    fail-open with normal Analytics bulkhead.

## 14. LLM Provider Capacity

Average LLM calls per run:

    2.95

Planning input tokens per call:

    4000

Planning output tokens per call:

    1000

Average tokens per call:

    5000

Formulas:

    rpm = research_rps * llm_calls_per_run * 60

    tpm = rpm * tokens_per_call

| Research RPS | RPM | TPM |
|---:|---:|---:|
| 0.1 | 17.7 | 88500 |
| 1 | 177 | 885000 |
| 5 | 885 | 4425000 |
| 10 | 1770 | 8850000 |

При расчёте provider capacity необходимо отдельно
учитывать retries, revisions и fallback.

Реальные лимиты определяются выбранными
моделями и provider policies.

Redis Global Rate Limiter unavailable:

    fail-closed for new paid calls.

## 15. LLM Cost Model

Стоимость вызова:

    input_tokens * input_price_per_million / 1000000
    +
    output_tokens * output_price_per_million / 1000000

Стоимость исследования:

    cost_per_call * average_llm_calls_per_run

Illustrative prices:

    input = 0.30 USD / 1M tokens
    output = 1.00 USD / 1M tokens

Illustrative average cost:

    cost_per_call = 0.0022 USD
    cost_per_run = 0.00649 USD

Цены используются только для моделирования.

Финансовые операции используют Decimal
и PostgreSQL NUMERIC.

## 16. Research Budget

Предлагаемые initial limits:

    DEFAULT_RUN_MAX_COST_USD = 0.05
    DEFAULT_RUN_MAX_LLM_CALLS = 10
    DEFAULT_RUN_MAX_TOOL_CALLS = 20
    DEFAULT_RUN_DEADLINE_SECONDS = 120

Backend передаёт разрешённый бюджет.

AI Service применяет серверные ограничения.

Каждый платный вызов требует предварительного
durable budget reservation.

Неопределённые LLM-операции сохраняют резерв.

Окончательные лимиты утверждаются в A-04.

## 17. PostgreSQL Connection Budget

| Process | Replicas | Pool Size | Max Overflow | Connections |
|---|---:|---:|---:|---:|
| API | 2 | 10 | 5 | 30 |
| Worker | 3 | 10 | 5 | 45 |
| Sweeper | 2 | 2 | 0 | 4 |
| Total | 7 | | | 79 |

Additional planning connections:

- LISTEN/NOTIFY: 2.
- Sweeper leadership: 2.
- Migration: 1.
- Monitoring/Administration: 5.
- Reserve: 15.

Total planning connection budget:

    104

PostgreSQL internal reservations и другие приложения
должны учитываться дополнительно.

Внешние HTTP/gRPC операции не выполняются
в открытой бизнес-транзакции.

## 18. PostgreSQL Transaction Capacity

Illustrative transactions per research:

    26

При research_rps=5:

    execution_tps = 130

Дополнительно учитываются GetRun, WatchRun,
Sweeper, retention и другие фоновые операции.

## 19. Heartbeat Capacity

Initial heartbeat interval:

    15 seconds

Formula:

    heartbeat_rps = active_runs / heartbeat_seconds

Heartbeat операции распределяются во времени.

Heartbeat не должен зависеть от завершения
текущего LLM-вызова.

## 20. Tenant Capacity

Предлагаемые лимиты:

    TENANT_MAX_ACTIVE_RUNS = 5
    TENANT_MAX_PENDING_RUNS = 20
    TENANT_MAX_OUTSTANDING_RUNS = 25

Tenant capacity обеспечивает защиту
от noisy neighbor.

## 21. Global Capacity

Предлагаемые лимиты:

    GLOBAL_MAX_ACTIVE_RUNS = 200
    GLOBAL_MAX_PENDING_RUNS = 1000
    GLOBAL_MAX_OUTSTANDING_RUNS = 1200

Outstanding:

    pending_runs + active_runs

Pending limit является защитным потолком,
а не нормальным рабочим размером очереди.

Admission Control должен учитывать:

- Pending capacity.
- Outstanding capacity.
- Remaining execution capacity.
- Queue age.
- Research deadline.
- Idempotency.

Recovery ранее принятого run не должен
приводить к потере исследования из-за
исчерпания лимита admission.

## 22. Effective System Capacity

Пропускная способность ограничивается
наиболее строгим ресурсом:

- Worker execution slots.
- Worker Analytics bulkhead.
- Worker LLM bulkhead.
- Global active capacity.
- Tenant active capacity.
- PostgreSQL.
- Analytics Service.
- Provider RPM.
- Provider TPM.
- Available budget.

Добавление Worker не устраняет
ограничения внешних зависимостей.

## 23. Fair-share Scheduling

Scheduler учитывает:

- Tenant active capacity.
- Tenant weight.
- Virtual runtime.
- Queue age.
- Request eligibility.

Один tenant не должен монополизировать
все глобальные Worker slots.

Конкретный алгоритм утверждается
в A-04 и реализуется на этапе E.

## 24. WatchRun Capacity

Target:

    2000 concurrent streams per API replica.

Необходимо:

- Separate unary capacity.
- Separate streaming quotas.
- Per-tenant stream limits.
- Bounded event buffers.
- Bounded event page size.
- Shared event dispatcher.
- Dedicated LISTEN connection per API replica.
- Replay from durable PostgreSQL events.
- Slow consumer handling.

Не допускается выделение отдельного
PostgreSQL connection на каждый WatchRun.

WatchRun disconnect не отменяет Research.

## 25. Deployment Profiles

### Development

- API replicas: 1.
- Worker replicas: 1.
- Sweeper replicas: 1.

### Initial Production Candidate

- API replicas: 2.
- Worker replicas: 2.
- Sweeper replicas: 2.
- PostgreSQL.
- Redis.

### Peak Production Candidate

- API replicas: 2.
- Worker replicas: 3.
- Sweeper replicas: 2.

Фактические ресурсы определяются
после нагрузочного тестирования.

## 26. Scaling Policy

Масштабирование Worker основывается на:

- Queue depth.
- Oldest accepted run age.
- Queue wait p95.
- Active slot utilization.
- PostgreSQL pool utilization.
- Analytics saturation.
- LLM RPM/TPM utilization.
- Available budget.

CPU utilization не является
единственным сигналом масштабирования.

Docker Swarm replicas изменяются
в рамках согласованной scaling policy.

## 27. Load Testing Profiles

| Profile | Purpose |
|---|---|
| Smoke | Basic execution |
| Normal | Expected traffic |
| Peak | Peak research traffic |
| Overload | Admission control |
| Soak | Memory and resource stability |
| Fairness | Tenant isolation and scheduling |
| Reconnect Storm | WatchRun recovery |
| Dependency Failure | Analytics and provider failure |
| Worker Chaos | Lease recovery and fencing |

Основная нагрузка тестируется
через FakeAnalytics и FakeLLMProvider.

Реальные платные вызовы тестируются
отдельно с ограниченным бюджетом.

## 28. Required Observability

- API request duration.
- API request count and status.
- Queue depth.
- Oldest accepted run age.
- Queue wait duration.
- Active runs.
- Worker slot utilization.
- Worker CPU and memory.
- PostgreSQL pool wait.
- PostgreSQL transaction duration.
- Analytics request duration.
- Analytics bulkhead wait.
- LLM request duration.
- LLM rate limit usage.
- LLM cost per run.
- Unknown LLM reserved cost.
- WatchRun active streams.
- WatchRun reconnect count.

Run ID и Tenant ID не используются
как высококардинальные Prometheus labels.

## 29. Definition of Done

- Research traffic profiles defined.
- API load profile defined.
- SLO documented.
- Worker capacity calculated.
- Analytics capacity calculated.
- LLM RPM and TPM calculated.
- LLM cost calculated.
- PostgreSQL connection budget calculated.
- PostgreSQL transaction load estimated.
- Tenant and global capacity documented.
- WatchRun capacity documented.
- Scaling policy documented.
- Load testing profiles documented.
- Assumptions separated from measured results.
- Capacity model reproducible through a local script.

## 30. Related Tasks

- A-04: Architecture Decision Records.
- D-03: Capacity Registry.
- D-07: Admission Control.
- E-02: Fair-share Scheduler.
- E-06: Worker Concurrency.
- G-06: Analytics Bulkhead.
- H-05: Global Rate Limiter.
- K-05: Streaming Limits.
- L-02: Scaling Policy.
- M-01: Load Profiles.
- M-06: Performance Report.
