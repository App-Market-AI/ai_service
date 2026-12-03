# AI Service V2 — gRPC Server

## Document Information

- Task: B-05
- Specification: 1.1
- Status: Proposed

## Transport

AI Service использует grpc.aio.Server.

Основной порт:

    40003

gRPC Server поддерживает:

- Unary-Unary RPC.
- Unary-Stream RPC.
- Message size limits.
- Concurrent RPC limits.
- Graceful shutdown.

## Interceptors

LoggingInterceptor реализует
grpc.aio.ServerInterceptor.

Поддерживаются:

- Unary-Unary handlers.
- Unary-Stream async generator handlers.

Correlation context передаётся через:

    x-correlation-id

Некорректные идентификаторы заменяются.

Interceptor не является authentication
или authorization mechanism.

Raw request и response payloads
не логируются.

## Health Protocol

Используется grpc.health.v1.Health.

Health services:

- Empty service name: readiness.
- liveness.
- readiness.
- ai.v1.AIService.

## Liveness

Показывает жизнеспособность gRPC процесса.

Временный отказ PostgreSQL
не изменяет liveness.

## Readiness

Показывает последнее известное состояние
обязательных инфраструктурных зависимостей.

Health Monitor выполняет фоновые проверки.

PostgreSQL unavailable:

    NOT_SERVING

PostgreSQL recovered:

    SERVING

Readiness не заменяет обработку ошибок
внутри Application Use Cases.

## Reflection

Reflection разрешён только
в development и testing.

Production reflection запрещён.

## Shutdown

Порядок остановки:

1. Stop Health Monitor.
2. Publish NOT_SERVING.
3. Stop accepting new RPC.
4. Wait for active RPC within grace period.
5. Stop gRPC Server.
6. Release infrastructure resources.

## Docker Healthcheck

Healthcheck command:

    python -m src.healthcheck

Supported modes:

- liveness.
- readiness.

## Security

AI Service находится внутри
доверенного внутреннего периметра.

Insecure gRPC разрешён только
согласно согласованному ADR.

Прямой публичный доступ запрещён.

Tenant authentication и ownership checks
реализуются отдельными задачами.

## Business API

На этапе B-05 StartResearch
возвращает UNIMPLEMENTED.

ACCEPTED разрешён только после
durable PostgreSQL commit.

## Testing

    make test-grpc

## Related ADR

- ADR-001
- ADR-002
- ADR-003
- ADR-014
- ADR-015
- ADR-017
