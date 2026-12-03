# AppMarketAI — AI Service

AI Service — асинхронный микросервис платформы
AppMarketAI, предназначенный для выполнения
аналитических исследований рынка мобильных приложений.

## Responsibilities

- Research lifecycle management.
- Durable research execution.
- Analytics Service integration.
- AI Agent orchestration.
- Evidence verification.
- LLM budget control.
- Answer validation.
- Research result persistence.

## Technology Stack

- Python 3.14.
- Poetry.
- gRPC.
- Protocol Buffers.
- PostgreSQL.
- SQLAlchemy Async.
- asyncpg.
- Alembic.
- Redis.
- LangGraph.
- LangChain Core.
- OpenRouter.
- Structlog.
- Pytest.
- Ruff.
- Mypy.
- Docker Compose.
- Docker Swarm.

Часть компонентов находится на этапе реализации.

## Architecture

Целевая архитектура предусматривает три процесса:

- AI API.
- AI Worker.
- AI Sweeper.

PostgreSQL является authoritative источником
состояния исследований.

AI Service взаимодействует с Analytics Service
только через gRPC.

Прямой доступ к Analytics PostgreSQL,
ClickHouse и Qdrant запрещён.

LLM-вызовы выполняются только через Gateway.

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Architecture Overview](docs/architecture/overview.md)
- [Research Lifecycle](docs/architecture/research-lifecycle.md)
- [Capacity Model](docs/architecture/capacity-model.md)
- [Architecture Decisions](docs/adr/README.md)
- [Failure Model](docs/architecture/failure-model.md)
- [Failure Test Matrix](docs/architecture/failure-test-matrix.md)
- [Definition of Done](docs/architecture/definition-of-done.md)
- [Acceptance Matrix](docs/architecture/acceptance-matrix.md)

## Requirements

- Python 3.14.
- Poetry 2.x.
- Git.
- GNU Make.
- Docker.
- Docker Compose.

## Installation

Clone repository with shared contracts:

```bash
git clone --recurse-submodules <repository-url>
```

For an existing repository:

```bash
git submodule update --init --recursive
```

Select Python Runtime:

```bash
poetry env use python3.14
```

Install development dependencies:

```bash
poetry sync --no-root --with dev
```

Install production dependencies:

```bash
poetry sync --no-root --only main
```

## Runtime Validation

```bash
poetry check --lock
```

```bash
poetry run python scripts/check_runtime.py --with-dev
```

## Protobuf Contracts

Shared contracts are stored in:

    contracts/shared/

Generated Python bindings:

    src/generated/

Contract generation:

```bash
make contracts-generate
```

Contract validation:

```bash
make contracts-check
```

Generated protobuf files must not be edited manually.

## Testing

Runtime tests:

```bash
make test-runtime
```

Architecture tests:

```bash
make test-architecture
```

Unit tests:

```bash
poetry run pytest tests/unit/ -q
```

Formatting:

```bash
poetry run ruff format src tests scripts
```

Linting:

```bash
poetry run ruff check src tests scripts
```

## Development Rules

- Follow the current implementation task.
- Follow Accepted ADR.
- Preserve tenant isolation.
- Do not bypass LLM budget restrictions.
- Do not access Analytics storage directly.
- Do not execute research inside StartResearch.
- Write comments and docstrings in Russian.
- Add tests for implemented functionality.
- Report actual validation results.

## Current Development Status

Stage A:

    Architecture foundation.

Stage B:

    Base infrastructure.

Research execution, Analytics V2 integration,
LLM Gateway and LangGraph pipelines
are implemented in subsequent stages.

## Security

Do not commit:

- API keys.
- Database credentials.
- Redis credentials.
- OpenRouter credentials.
- Local environment files.
- Sensitive user data.

Use environment-based configuration
and the approved secrets management policy.
