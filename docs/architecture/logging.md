# AI Service V2 — Structured Logging

## Document Information

- Task: B-03
- Specification: 1.1
- Status: Proposed

## Technology

AI Service использует:

- Python logging.
- Structlog.
- Context Variables.
- Bounded logging queue.
- Background logging thread.

## Output

Development:

    Console or JSON.

Production:

    JSON to stdout.

File logging разрешено для локальной диагностики.

## Event Format

Каждое событие содержит:

- event.
- level.
- timestamp.
- logger.
- service.
- service_version.
- environment.
- process_role.
- instance_id.

## Correlation Context

Поддерживаются:

- trace_id.
- span_id.
- correlation_id.
- request_id.
- tenant_id.
- user_id.
- run_id.
- worker_id.
- attempt.
- fence.
- operation_id.
- node.
- branch_id.

Context устанавливается внутри operation scope.

После завершения операции предыдущий
контекст восстанавливается.

## Security

Используется allowlist разрешённых полей.

Дополнительно выполняется маскирование:

- Known secrets.
- API keys.
- Authorization values.
- Email addresses.
- JWT.
- Database credentials.

Произвольные payloads не сохраняются.

User query, review content, prompts
и provider response bodies не логируются.

Сообщения исключений не сохраняются
без специальной безопасной обработки.

## Exception Handling

Для обычного exception logging сохраняется:

- Stable event name.
- Error type.
- Error code when available.
- Operation context.

Raw traceback и exception message
по умолчанию не записываются.

## Queue Policy

Logging queue имеет ограниченный размер.

При переполнении новые записи отбрасываются.

Количество отброшенных записей учитывается.

Logging queue не является durable storage.

## Shutdown

Logging shutdown выполняет bounded drain.

Время ожидания определяется:

    LOG_SHUTDOWN_TIMEOUT_SECONDS

При зависании внешнего output полное
сохранение записей не гарантируется.

## Standard Logging

Логи сторонних библиотек проходят
через общий безопасный обработчик.

Произвольные сообщения сторонних библиотек
по умолчанию заменяются стабильным событием.

## Durable Events

Research lifecycle, budget settlement
и financial operations сохраняются
в PostgreSQL.

Application logging не заменяет:

- Run Events.
- LLM Ledger.
- Research Registry.
- Budget Registry.

## Observability

Prometheus, OpenTelemetry и LangSmith
подключаются отдельными задачами.

Tenant ID и Run ID не используются
как Prometheus metric labels.

## Related ADR

- ADR-002
- ADR-009
- ADR-010
- ADR-013
- ADR-017

## Acceptance

- Structured JSON.
- Context correlation.
- Async context isolation.
- Secret protection.
- PII field protection.
- Bounded queue.
- Graceful shutdown.
- Shared API and Worker format.
