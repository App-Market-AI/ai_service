# AI Service V2 — Configuration

## Document Information

- Task: B-02
- Specification: 1.1
- Status: Proposed

## Configuration Source

AI Service использует Pydantic Settings.

Основная конфигурация:

    src/core/config.py

Группы конфигурации:

    src/core/settings/

Шаблон окружения:

    .env.example

## Process Roles

Поддерживаемые роли:

- api
- worker
- sweeper
- migrate

Каждая роль получает необходимые настройки.

Платная LLM-конфигурация обязательна только
для Worker с включённым LLM Gateway.

## Settings Groups

- Application.
- PostgreSQL.
- Redis.
- gRPC.
- Logging.
- Research.
- Worker.
- Sweeper.
- Capacity.
- Analytics.
- LLM.
- LangGraph.
- Streaming.
- Retention.
- Observability.

## Security

Секреты представлены через SecretStr.

Секреты не должны попадать в:

- Logs.
- Validation error responses.
- Metrics.
- Traces.
- Git.

В production запрещены:

- APP_DEBUG.
- POSTGRES_ECHO.
- GRPC_REFLECTION_ENABLED.
- Raw LangSmith input tracing.
- Raw LangSmith output tracing.

## Validation

Конфигурация проходит:

- Field validation.
- Cross-field validation.
- Process role validation.
- Production safety validation.

Некорректная конфигурация приводит
к fail-fast завершению процесса.

## Runtime Immutability

AppSettings является immutable configuration.

Динамические authoritative capacity limits
хранятся в PostgreSQL.

## Feature Flags

До реализации соответствующих компонентов
следующие возможности выключены:

- Analytics Client.
- LLM Gateway.
- LangGraph.
- WatchRun.
- Retention Runner.
- Prometheus.
- OpenTelemetry.
- LangSmith.

Наличие настройки не означает,
что соответствующий компонент реализован.

## Validation Commands

    make check-config

    make test-config

## Related ADR

- ADR-002
- ADR-003
- ADR-005
- ADR-007
- ADR-009
- ADR-010
- ADR-011
- ADR-012
- ADR-014
- ADR-016
- ADR-017
