# AppMarketAI — Current Project Status

## Architecture

Version: 3.0

Projects:

- ai_service — Control Plane.
- ai_worker_service — Execution Plane.

Main specification:

TZ_AI_Service_i_AI_Worker_v3_0.pdf

Source snapshot:

ai_service(20261205-205229).zip

## Implemented

### Stage A — Architecture

- Architecture Foundation.
- Research Lifecycle.
- Capacity Model.
- ADR.
- Failure Model.
- Definition of Done.

### Stage B — Infrastructure

- Poetry configuration.
- Application Settings.
- Structured Logging.
- PostgreSQL Client.
- Redis Client.
- gRPC Server.
- Health Checking.
- Docker Compose.
- Local Quality Gates.

### Stage C — Transport

- Protocol Buffers Contracts.
- Request Context.
- Identity Validation.
- Request DTO.
- Response DTO.
- Limits Validation.
- Canonical Payload Hash.
- Error Mapping.
- Application Ports.
- gRPC Transport Tests.

### Stage D — Research Registry

- Research Domain Models.
- Lifecycle Policy.
- Budget Policy.
- Research Registry ORM Models.
- Tenant Capacity.
- Global Capacity.
- Durable Events.
- Results.
- Metrics.
- Research Repositories.
- Unit of Work.
- Durable StartResearch.
- Admission Control.

## Current Database

Latest known revision:

6c3521ce2a0d

Existing capacity architecture:

ai_global_capacity
ai_tenant_capacity

Lease fields currently belong to ai_research_runs.

## Prepared but Not Activated

- Durable StartResearch gRPC integration.
- GetRun contract.
- CancelRun contract.
- WatchRun contract.
- Worker lifecycle domain policies.
- Initial Evidence schema.
- Initial Checkpoint schema.
- Initial LLM operation schema.

## Not Implemented

- Scheduling Domain Models E-01.
- Sharded Capacity.
- Capacity Rebalancer.
- PostgreSQL Scheduler.
- Transactional Batch Claim.
- Separate Lease Table.
- HeartbeatBatch.
- Automatic Sweeper.
- Internal Execution gRPC API.
- Durable Command Receipts.
- Transactional Outbox.
- Kafka Producer.
- Kafka Consumer.
- AI Worker Service.
- Analytics Tools.
- LLM Gateway.
- Durable LLM Authorization.
- LangGraph Runtime.
- Answer Reviewer Runtime.
- Production RLS.
- Production Autoscaling.

## Current Task

V3-01 — Architecture Adaptation.

## Next Task

V3-02 — Scheduling Domain Models
according to architecture v3.0.

## Security Gates

До активации durable API обязательны:

- Globally unique tenant namespace.
- PostgreSQL database roles.
- Row Level Security.
- Service authorization.
- Cross-tenant integration tests.

## Validation Status

Наличие исходного кода подтверждено анализом архива.

Полный актуальный make verify
не подтверждён новым запуском.

Production readiness не достигнута.

## Development Rules

Не считать документацию заменой проверки кода.

Перед изменением компонента проверять
фактическую реализацию, миграции и тесты.

Следовать актуальному ТЗ v3.0.

GitHub Actions не используются.
