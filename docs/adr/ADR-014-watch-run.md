# ADR-014 — WatchRun and Durable Event Delivery

## Status

Accepted

## Context

Backend должен получать информацию о ходе
выполнения исследования.

Потеря gRPC connection не должна приводить
к потере событий или отмене исследования.

## Alternatives

1. In-memory event subscribers.
2. Redis Pub/Sub only.
3. Kafka event stream.
4. PostgreSQL Event Log + LISTEN/NOTIFY.

## Decision

Использовать PostgreSQL durable event log:

    ai_run_events

WatchRun реализуется как gRPC server-streaming.

Каждое событие содержит:

- run_id.
- seq.
- event_type.
- payload.
- created_at.

Sequence уникален в рамках run:

    UNIQUE(run_id, seq)

## Event Persistence

Lifecycle events записываются атомарно
с изменением Research Run.

Seq выдаётся транзакционным механизмом,
который обеспечивает упорядоченность
событий конкретного run.

## Replay

Backend передаёт after_seq.

AI API читает события:

    seq > after_seq

События передаются в порядке seq.

## Notifications

LISTEN/NOTIFY используется только
как wakeup mechanism.

Источник истины:

    PostgreSQL Event Log

При потерянном NOTIFY используется polling.

## Watch Flow

1. Validate request context.
2. Validate run ownership.
3. Register local subscription.
4. Read durable events after after_seq.
5. Send ordered events.
6. Wait for notification or polling interval.
7. Read newly committed events.
8. Repeat until terminal condition.

Подписка и replay должны исключать
потерю событий между чтением и ожиданием.

## Streaming Limits

Предусматриваются:

- Global stream limit.
- Per-tenant stream limit.
- Bounded event buffer.
- Bounded page size.
- Slow consumer protection.
- Stream cancellation.
- Idle timeout.

## Database Connections

Не допускается отдельное постоянное
PostgreSQL connection на каждый WatchRun.

Предлагается shared dispatcher
и отдельное LISTEN connection на API replica.

## Terminal Handling

После доставки terminal event
stream завершается.

Если клиент уже получил terminal event,
повторное подключение не ожидает новые события.

Если события удалены retention policy,
клиент получает предусмотренную contract error
и может обратиться к GetRun,
если результат ещё доступен.

## Invariants

1. Durable events сохраняются до отправки.
2. NOTIFY не является authoritative event storage.
3. Stream disconnect не отменяет Research Run.
4. События передаются в порядке seq.
5. Reconnect поддерживает replay.
6. Клиент дедуплицирует повторно полученные события.
7. Slow consumer не блокирует Worker.

## Consequences

Advantages:

- Reconnect support.
- Durable progress history.
- Отсутствие отдельного брокера событий.

Trade-offs:

- Дополнительная PostgreSQL нагрузка.
- Необходим retention.
- Необходимо контролировать event payload size.

## Validation

- Reconnect after seq.
- Duplicate notification.
- Lost notification.
- Listener restart.
- Slow consumer.
- Foreign tenant access.
- Terminal stream closure.
- Expired event history.
- Concurrent event append.

## Related Tasks

- D-04
- K-01
- K-02
- K-03
- K-04
- K-05
- L-05
