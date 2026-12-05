# ADR-018 — Control Plane and Execution Plane Separation

## Status

Accepted

## Context

Первоначальная архитектура AI Service V2 предполагала
размещение API, Worker Runtime, LangGraph, Analytics Tools
и LLM Gateway в одном Python-проекте.

Спецификация v3.0 разделяет систему на два независимых
микросервиса:

- ai_service;
- ai_worker_service.

Необходимо сохранить существующие гарантии
транзакционной атомарности, идемпотентности,
изоляции tenant и контроля ресурсов.

## Alternatives

### Alternative 1 — Single repository

API и Worker находятся в одном репозитории
и используют общий Docker Image.

### Alternative 2 — Separate repositories with shared database

API и Worker находятся в разных репозиториях,
но напрямую используют одну PostgreSQL database.

### Alternative 3 — Separate repositories with internal API

AI Service владеет PostgreSQL Research Registry.

AI Worker Service выполняет исследования и обращается
к Research Registry исключительно через Internal gRPC API.

Kafka используется для уведомления о доступной работе.

## Decision

Выбрана Alternative 3.

### AI Service — Control Plane

Ответственность:

- Public gRPC API.
- Internal Execution gRPC API.
- Research Registry.
- Admission Control.
- Tenant and Global Capacity.
- Fair-share Scheduler.
- Transactional Claim.
- Lease and Fencing.
- Cancellation.
- Recovery and Sweeper.
- Durable LLM Ledger.
- Evidence and Metrics Persistence.
- Checkpoint Persistence.
- Atomic Finalization.
- Transactional Outbox.
- Kafka Producer.
- WatchRun.
- Retention.

### AI Worker Service — Execution Plane

Ответственность:

- Kafka Consumer.
- Internal Execution gRPC Client.
- Worker Runtime.
- Local Concurrency.
- Heartbeat Client.
- Cancellation Monitor.
- Research Executor.
- Analytics gRPC Client.
- Analytics Tools.
- Redis Cache.
- Distributed Rate Limiter.
- LLM Gateway.
- OpenRouter Adapter.
- LangGraph.
- AI Agents.
- Answer Reviewer.
- LangSmith.

### Deployment

Отдельные Git repositories:

- ai_service;
- ai_worker_service.

Отдельные Docker Images:

- appmarket-ai;
- appmarket-ai-worker.

Общие Protocol Buffers Contracts хранятся
в appmarket-contracts.

Development deployment использует Docker Compose.

Production deployment предусматривает Docker Swarm.

GitHub Actions не используются.

## Invariants

1. PostgreSQL Research Registry имеет одного владельца:
   AI Service.

2. AI Worker Service не имеет прямого доступа
   к PostgreSQL AI Service.

3. Kafka не является authoritative источником
   состояния исследований.

4. Kafka notification не предоставляет право
   выполнять исследование.

5. Worker начинает выполнение только после
   подтверждённого durable Claim.

6. AI Service проверяет ownership, fence,
   lease, deadline и cancellation согласно
   семантике каждой операции.

7. Worker не может самостоятельно изменять
   persistent capacity counters.

8. Внешний сетевой I/O не выполняется
   внутри PostgreSQL-транзакций.

9. Все платные LLM-вызовы проходят через
   LLM Gateway и durable authorization.

10. UNKNOWN LLM operation не повторяется.

11. AI Service не запускает LangGraph,
    Analytics Tools или LLM Provider.

12. AI Worker Service не обращается напрямую
    к ClickHouse или Qdrant.

13. Answer Reviewer является обязательным
    этапом проверки результата.

14. Terminal Answer публикуется только
    AI Service через atomic finalization.

15. Public и Internal API имеют отдельные
    границы авторизации.

16. Без выполнения security prerequisites
    durable API не активируется для реальных
    пользователей и платных провайдеров.

## Consequences

### Positive

- Независимое масштабирование API и Worker.
- Единый владелец PostgreSQL schema.
- Отсутствие общей ORM между микросервисами.
- Централизованный контроль бюджета.
- Централизованный контроль Lease и Fencing.
- Независимые deployment lifecycle.
- Разделение управляющих и вычислительных ресурсов.

### Negative

- Дополнительные Internal gRPC calls.
- Необходимость service authentication.
- Необходимость durable command receipts.
- Более сложное межсервисное тестирование.
- AI Service становится критической зависимостью
  Worker Runtime.

### Migration Plan

1. Сохранить существующие компоненты A-D.
2. Актуализировать архитектурные документы.
3. Дополнить Scheduling Domain Models.
4. Реализовать Sharded Capacity.
5. Выделить Worker Lease в отдельную таблицу.
6. Реализовать Scheduler и lifecycle transactions.
7. Реализовать security prerequisites.
8. Добавить Internal Execution API.
9. Создать ai_worker_service.
10. Проверить durable mock E2E через polling.
11. Добавить Transactional Outbox и Kafka.
12. Реализовать Analytics, LLM и LangGraph pipeline.
13. Удалить неиспользуемые execution dependencies
    из AI Service после проверки их использования.

### Compatibility with Existing ADR

ADR-001:
PostgreSQL остаётся authoritative queue.
Kafka используется только как wakeup mechanism.

ADR-002:
Требуется согласование отдельной авторизации
Internal Execution API.

ADR-005, ADR-006:
Требуется revision для Sharded Capacity
и cost-based Virtual Runtime.

ADR-007:
Требуется revision для отдельной lease table,
batch heartbeat и межсервисного fencing.

ADR-008:
Правила атомарных транзакций сохраняются.

ADR-009, ADR-010:
Durable ledger принадлежит AI Service.
LLM Gateway принадлежит AI Worker Service.

ADR-011:
Analytics gRPC Client и Tools находятся
в AI Worker Service.

ADR-012:
Checkpoint Persistence выполняется AI Service.
LangGraph runtime находится в Worker.

ADR-013:
Answer Reviewer выполняется Worker.
Final result validation выполняется AI Service.

ADR-014:
WatchRun остаётся частью AI Service.

ADR-015, ADR-016:
RLS и Retention остаются обязательными.

ADR-017:
Deployment выполняется из двух независимых
Docker Images. Compose, затем Swarm.

Новые алгоритмы и детали схем данных не считаются
реализованными или окончательно согласованными
только на основании ADR-018.

## Validation

- Architecture import boundary tests.
- No execution runtime inside AI Service.
- No direct database access from Worker.
- Internal API authorization tests.
- Durable claim idempotency tests.
- Fencing and expired lease tests.
- Kafka failure and duplicate delivery tests.
- Independent deployment and scaling tests.
- Mock end-to-end research execution.
- Local make verify quality gate.

## Related Tasks

- V3-01 — Architecture Adaptation.
- V3-02 — Scheduling Domain Models.
- E-02 — Fair-share Scheduler.
- E-03 — Transactional Claim.
- E-04 — Lease Management.
- E-05 — Recovery.
- F — Worker Runtime.
- G — Analytics Integration.
- H — LLM Gateway and Ledger.
- I — LangGraph.
- J — Evidence and Reviewer.
- K — Streaming.
- L — Deployment and Security.
- N — Kafka Task Delivery.
