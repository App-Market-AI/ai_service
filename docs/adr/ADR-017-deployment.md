# ADR-017 — Deployment and Observability

## Status

Accepted

## Context

AI Service должен поддерживать независимое
масштабирование API и Worker.

Необходимо сохранить согласованный
инфраструктурный стек AppMarketAI.

## Alternatives

1. Single process deployment.
2. Docker Compose only.
3. Kubernetes + Helm + KEDA.
4. Docker Compose + Docker Swarm.

## Decision

Development:

    Docker Compose

Production:

    Docker Swarm

Используется один Docker Image
с независимыми entrypoints:

- ai-api.
- ai-worker.
- ai-sweeper.

Kubernetes, Helm, HPA и KEDA
не входят в scope текущего MVP.

## Deployment

Все процессы используют:

- Совместимую схему PostgreSQL.
- Зафиксированную версию приложения.
- Environment-based configuration.
- Independent resource limits.
- Independent lifecycle.
- Graceful shutdown.

Миграции запускаются контролируемой операцией,
а не одновременно каждой репликой.

## Scaling

API масштабируется по:

- API RPS.
- Request latency.
- Active streams.
- CPU.
- Memory.
- PostgreSQL pool utilization.

Worker масштабируется по:

- Active run slots.
- Queue depth.
- Queue age.
- Queue wait.
- PostgreSQL capacity.
- Analytics capacity.
- LLM provider quota.

Sweeper использует согласованную
leadership или coordination policy.

## Observability

Используются:

- Structlog.
- OpenTelemetry.
- Prometheus.
- LangSmith.

Structlog:

    Structured application logging.

OpenTelemetry:

    Distributed service tracing.

Prometheus:

    Operational metrics and SLO.

LangSmith:

    LangGraph and AI Agent observability.

## Sensitive Data

Не допускается запись секретов в:

- Logs.
- Metrics.
- Traces.
- Checkpoints.
- GraphState.
- Error responses.

Отправка пользовательских запросов,
исходных отзывов и полных prompts в LangSmith
регулируется отдельной data policy.

## Invariants

1. API и Worker масштабируются независимо.
2. AI Service не публикуется напрямую в интернет.
3. Shutdown не теряет accepted runs.
4. Миграции контролируются.
5. Resource limits определяются Capacity Model.
6. Observability не является источником истины.
7. LangSmith не обходит LLM Gateway.
8. Prometheus не использует run_id и tenant_id
   как высококардинальные labels.

## Consequences

Advantages:

- Соответствие инфраструктуре проекта.
- Независимое масштабирование компонентов.
- Наблюдаемость аналитических исследований.

Trade-offs:

- Необходима отдельная scaling policy для Swarm.
- HA PostgreSQL и Redis требуют отдельного проектирования.
- Необходим контроль совместимости версий
  при rolling deployment.

## Validation

- Docker Compose smoke test.
- Independent process startup.
- Swarm rolling deployment.
- Worker graceful shutdown.
- API readiness.
- Worker recovery.
- Distributed tracing.
- Secret redaction.
- Backup and restore drill.

## Related Tasks

- B-06
- F-06
- L-01
- L-02
- L-03
- L-06
- L-07
- M-05
- M-06
