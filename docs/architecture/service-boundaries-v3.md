# AppMarketAI — AI Architecture v3.0

## Source of Truth

Основное техническое задание:

TZ_AI_Service_i_AI_Worker_v3_0.pdf

Архитектурное решение:

ADR-018 — Control Plane and Execution Plane Separation.

Актуальный снимок исходного кода:

ai_service(20261205-205229).zip

## Service Boundaries

AI Service является Control Plane.

AI Worker Service является Execution Plane.

Микросервисы используют разные репозитории,
Docker Images и lifecycle.

Общими являются Protocol Buffers Contracts,
но не ORM Models и не Database Repositories.

## Topology

    Backend Service
            |
        Public gRPC
            |
        AI Service
            |
        PostgreSQL
            |
        Transactional Outbox
            |
          Kafka
            |
      AI Worker Service
            |
            +-- Internal gRPC -> AI Service
            |
            +-- Analytics gRPC -> Analytics Service
            |
            +-- Redis
            |
            +-- OpenRouter
            |
            +-- LangGraph
            |
            +-- Answer Reviewer
            |
            +-- LangSmith

## AI Service Responsibilities

- Public API.
- Internal Execution API.
- Admission Control.
- Research Registry.
- Durable queue.
- Scheduling.
- Capacity.
- Lease and Fencing.
- Recovery.
- Durable financial ledger.
- Durable artifacts.
- Finalization.
- Kafka Producer and Outbox.
- WatchRun.
- Retention.

## AI Worker Service Responsibilities

- Kafka Consumer.
- Claim loop.
- Local concurrency.
- Heartbeat and cancellation monitoring.
- Research execution.
- Analytics tools.
- LLM Gateway.
- Redis RPM and TPM limiter.
- LangGraph.
- AI Agents.
- Answer Reviewer.
- LangSmith.

## Storage Ownership

PostgreSQL Research Registry принадлежит AI Service.

AI Worker Service не получает PostgreSQL DSN
и не использует Registry ORM Models.

Все durable operations выполняются через
Internal Execution gRPC API.

Worker Redis используется для Analytics Cache
и распределённого Rate Limiting.

Redis не является источником истины
для ResearchRun и финансового ledger.

## Task Delivery

StartResearch атомарно создаёт:

- ResearchRun.
- Capacity reservation.
- Durable event.
- Outbox record.

Kafka Publisher отправляет ready notification.

Kafka Consumer передаёт wakeup сигнал
в Worker Runtime.

Worker Runtime вызывает ClaimResearch.

AI Service выбирает исследование
согласно Fair-share Scheduler.

Kafka event не определяет конкретный Run,
который обязан выполнить Worker.

Polling остаётся резервным способом
получения доступной работы.

## Durable Execution

Worker получает immutable ExecutionContext
после успешного Claim.

Защищённые операции проверяют:

- tenant;
- worker ownership;
- fence;
- status;
- lease;
- deadline;
- operation-specific cancellation rules.

Нельзя выполнять сетевой I/O внутри
PostgreSQL-транзакции.

При потере права владения Worker прекращает
новые операции.

Sweeper восстанавливает исследования
с истёкшим Lease.

## LLM Execution

AI Service управляет durable бюджетом.

AI Worker Service выполняет HTTP-вызовы
провайдера через LLM Gateway.

Для платной отправки необходимы:

1. Допустимая модель и оценка стоимости.
2. Локальный LLM slot.
3. Distributed Redis permit.
4. Durable send authorization.
5. Действующее execution ownership.

UNKNOWN не разрешает повторную отправку.

Поздний settlement выполняется только
через согласованный maintenance API.

## Analytics

Все аналитические данные Worker получает
через Analytics Service gRPC.

Прямое обращение к ClickHouse и Qdrant
запрещено обоим AI-микросервисам.

## Final Answer

Worker выполняет Answer Reviewer.

AI Service проверяет структуру результата,
ссылки на сохранённые артефакты и lifecycle.

Answer публикуется только через
atomic FinalizeResearch.

## High-load Adaptations

Целевые изменения v3.0:

- Sharded Capacity.
- Cost-based Virtual Runtime.
- Separate Lease Table.
- Batch Claim.
- Batch Heartbeat.
- Long-poll Claim.
- Durable command receipts.
- Batched WatchRun polling.
- Internal API Circuit Breaker.

Детали реализуются отдельными задачами.

Partitioning требует безопасного retention design.

Terminal Cache требует проверки актуальной
версии usage и evidence metadata.

Redis limiter остаётся fail-closed,
пока безопасные распределённые аварийные
квоты не спроектированы и не проверены.

## Current Implementation

Этапы A-D реализованы в application
и persistence scope.

Durable public API ещё не активирован.

Новые компоненты v3.0 находятся в разработке.

Существующие Domain Models, Repositories,
Admission Control и Unit of Work сохраняются.

## Quality Gates

- make format
- make lint
- make typecheck
- make test-architecture
- make verify-fast
- make verify

GitHub Actions не используются.
