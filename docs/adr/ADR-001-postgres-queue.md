# ADR-001 — PostgreSQL Research Queue

## Status

Accepted

## Context

AI Service выполняет длительные аналитические исследования,
которые могут занимать десятки секунд.

API не должен ожидать завершения исследования.

Необходимо обеспечить надёжное сохранение задач,
конкурентное выполнение, восстановление после отказов
и атомарное управление жизненным циклом.

## Alternatives

1. In-memory asyncio background tasks.
2. Redis Queue.
3. Celery + Message Broker.
4. Kafka.
5. PostgreSQL Durable Queue.

## Decision

Использовать PostgreSQL как authoritative очередь исследований.

Исследование сохраняется в PostgreSQL до подтверждения
успешного выполнения StartResearch.

Worker получает исследования с использованием
транзакционных блокировок и FOR UPDATE SKIP LOCKED.

Redis используется только для вспомогательных задач:

- Analytics Cache.
- Singleflight.
- Global LLM Rate Limiter.

Kafka, Celery и RabbitMQ не используются
для выполнения исследований внутри AI Service.

## Rationale

PostgreSQL позволяет атомарно сохранять:

- Research Run.
- Research Status.
- Capacity.
- Budget.
- Run Events.

Отдельный брокер потребовал бы дополнительного механизма
согласованности между очередью и состоянием исследования.

## Invariants

1. StartResearch возвращает ACCEPTED только после COMMIT.
2. Worker выполняет исследование только после durable claim.
3. PostgreSQL является источником истины.
4. Redis не является Research Registry.
5. API не запускает LangGraph.
6. Потеря процесса не должна приводить к потере
   подтверждённого исследования в согласованной модели отказов.

## Consequences

Advantages:

- Атомарность.
- Простая модель согласованности.
- Восстановление после перезапуска Worker.
- Отсутствие дополнительного брокера.

Trade-offs:

- Дополнительная нагрузка на PostgreSQL.
- Необходимость оптимизации Claim SQL.
- Возможная конкуренция за capacity rows.
- Необходимость контроля индексов, WAL и autovacuum.

## Validation

- Concurrent StartResearch.
- Concurrent Claim.
- Idempotency.
- Transaction rollback.
- Worker crash recovery.
- PostgreSQL load testing.

## Related Tasks

- D-02
- D-05
- D-06
- E-03
- E-07
- F-07
- M-03
