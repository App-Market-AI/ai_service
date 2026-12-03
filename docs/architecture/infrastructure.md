# AI Service V2 — Infrastructure

## Document Information

- Task: B-04
- Specification: 1.1
- Status: Proposed

## PostgreSQL

AI Service использует:

- SQLAlchemy AsyncEngine.
- asyncpg.
- AsyncSession.
- async_sessionmaker.
- Connection Pool.

Каждый процесс владеет собственным Engine.

AsyncSession не используется одновременно
несколькими независимыми asyncio tasks.

Application Layer определяет transaction boundaries.

UnitOfWork реализуется в D-05.

## Connection Pool

Поддерживаются:

- Pool Size.
- Max Overflow.
- Pool Timeout.
- Pool Recycle.
- Pool Pre Ping.
- Pool LIFO.

Максимальное количество соединений
рассчитывается для всех процессов сервиса.

## PostgreSQL Timeouts

Поддерживаются:

- Connection Timeout.
- Command Timeout.
- Statement Timeout.
- Lock Timeout.
- Startup Timeout.
- Health Check Timeout.

Индивидуальные transaction-local timeouts
реализуются на Application boundary.

Миграции не используют автоматически
короткие business statement timeouts.

## Redis

Redis используется для:

- Analytics Cache.
- Singleflight.
- Global LLM Rate Limiter.

Redis не является Research Registry.

Базовый клиент не скрывает
инфраструктурные исключения.

## Redis Failure Policy

Analytics Cache:

    Fail-open.

Global LLM Rate Limiter:

    Fail-closed.

Конкретные политики реализуются
в компонентах G-05 и H-05.

## Lifecycle

Infrastructure Lifespan управляет:

- Resource initialization.
- Startup validation.
- Dependency ownership.
- Partial startup cleanup.
- Reverse-order shutdown.

API использует PostgreSQL.

Worker использует PostgreSQL
и необходимые Redis capabilities.

Sweeper использует PostgreSQL.

## Health Checks

PostgreSQL:

    SELECT 1

Redis:

    PING

Dependency Health определяет доступность
обязательной инфраструктуры.

Публичные gRPC readiness и liveness
реализуются в B-05.

## Resource Ownership

ApplicationResources содержит
ресурсы конкретного процесса.

Domain не зависит от ApplicationResources.

Use Cases получают необходимые Ports
через Dependency Injection.

## Testing

Unit Tests:

    make test-infrastructure-unit

Integration Tests:

    make test-infrastructure-integration

Integration tests используют отдельные
PostgreSQL и Redis containers.

Production data не используется.

## Related ADR

- ADR-001
- ADR-005
- ADR-008
- ADR-009
- ADR-011
- ADR-015
- ADR-017
