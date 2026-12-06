# PROJECT OVERVIEW

## Current Architecture — v3.0

Актуальные границы ответственности определяются:

- [Service Boundaries v3.0](architecture/service-boundaries-v3.md)
- [ADR-018](adr/ADR-018-control-execution-plane.md)

AI Service является управляющим микросервисом.

AI Worker Service является отдельным
исполнительным микросервисом.

Исторические схемы AI Service V2 необходимо
рассматривать с учётом этого разделения.

Название проекта: AppMarketAI.

Текущий микросервис: ai_service.

AI Service — асинхронный Python-микросервис, предназначенный для выполнения аналитических исследований рынка мобильных приложений с использованием LLM и AI-агентов.

Основные цели:

- Анализ рынка мобильных приложений.
- Анализ конкурентов и перспективных ниш.
- Анализ пользовательских отзывов.
- Семантический поиск аналитических данных.
- Оркестрация AI-агентов.
- Формирование и проверка аналитических ответов.
- Управление состоянием выполнения AI-исследований.

Проект находится в стадии активной разработки. Не считай запланированные компоненты уже реализованными.

# TECHNOLOGY STACK

Основной технологический стек текущего микросервиса:

- Python >=3.14,<3.16.
- Poetry — управление зависимостями.
- Pydantic и Pydantic Settings — конфигурация и валидация.
- grpcio и grpc.aio — межсервисное взаимодействие.
- Protocol Buffers — межсервисные контракты.
- PostgreSQL — персистентное хранение данных.
- SQLAlchemy — асинхронная работа с базой данных.
- asyncpg — драйвер PostgreSQL.
- Alembic — миграции.
- redis.asyncio — асинхронная работа с Redis.
- LangGraph — планируемая оркестрация AI-агентов.
- LangChain Core — компоненты взаимодействия с LLM.
- HTTPX — асинхронные HTTP-запросы.
- Structlog — структурированное логирование.
- Pytest и pytest-asyncio — тестирование.
- Ruff — линтинг и форматирование.
- Mypy — статическая проверка типов.
- Docker и Docker Compose — планируемое контейнерное развёртывание.

Источники информации о версиях зависимостей: pyproject.toml и poetry.lock.

Не используй технологии только потому, что они перечислены в разделе EXPERTISE.

# PROJECT STRUCTURE

Фактическая структура репозитория:

```text
ai_service/
├── contracts/
│   └── shared/
│       ├── proto/
│       │   ├── ai/v1/
│       │   ├── analytics/v1/
│       │   ├── embedding/v1/
│       │   ├── notification_external/v1/
│       │   └── scraper/v1/
│       ├── events/
│       └── Makefile
│
├── docker/
│   └── app/
│       ├── Dockerfile
│       └── docker-compose.yml
│
├── migrations/
│   ├── versions/
│   ├── env.py
│   └── script.py.mako
│
├── src/
│   ├── api/
│   ├── core/
│   │   ├── config.py
│   │   └── lifespan.py
│   ├── domain/
│   ├── graph/
│   ├── llm/
│   ├── worker/
│   ├── security/
│   ├── generated/
│   ├── infrastructure/
│   │   ├── postgres/
│   │   │   ├── models/
│   │   │   ├── repositories/
│   │   │   │   └── base.py
│   │   │   └── base.py
│   │       └── client.py
│   │   └── redis/
│   │       └── client.py
│   ├── observability/
│   │   └── logging.py
│   ├── presentation/
│   │   └── grpc/
│   │       ├── interceptors/
│   │       │   └── unary.py
│   │       ├── mappers/
│   │       ├── servicers/
│   │       │   └── ai_service.py
│   │       └── server.py
│   └── main_api.py
│
├── tests/
├── logs/
├── .env.example
├── AGENTS.md
├── alembic.ini
├── Makefile
├── poetry.lock
├── pyproject.toml
└── README.md
```

В текущем проекте используются названия директорий infrastructure и security. Не переименовывай их без отдельной задачи.

Наличие директории не означает наличие реализованной функциональности.

# LAYER RESPONSIBILITIES

## src/core/

Ответственность:

- Конфигурация приложения.
- Настройки окружения.
- Управление жизненным циклом приложения.
- Инициализация и освобождение инфраструктурных ресурсов.
- Сборка зависимостей приложения.

Существующая конфигурация: AppSettings в src/core/config.py.

Используй существующий объект settings.

Не создавай дублирующие конфигурационные классы без необходимости.

## src/domain/

Предназначен для доменных моделей, сущностей, бизнес-правил, исключений и абстракций.

Доменный слой не должен напрямую зависеть от gRPC, Redis, SQLAlchemy или конкретного LLM-провайдера.

- [Research Lifecycle — A-02](architecture/research-lifecycle.md)
- [Capacity Model and SLO — A-03](architecture/capacity-model.md)

## src/api/

Назначение директории пока не закреплено реализацией.

Не создавай здесь новый HTTP API или альтернативный транспортный слой без соответствующей задачи.

## src/presentation/grpc/

Ответственность:

- Приём gRPC-запросов.
- Валидация входных данных.
- Преобразование protobuf-сообщений.
- Вызов прикладной логики.
- Преобразование результатов в gRPC responses.
- Преобразование ошибок в gRPC StatusCode.
- Health Check.
- Reflection.
- Interceptors.

Существующие компоненты:

- GrpcServer.
- AIService.
- UnaryUnaryInterceptor.

Не размещай сложную бизнес-логику непосредственно в gRPC servicers.

Не передавай protobuf-сообщения в доменный слой без необходимости.

## src/infrastructure/

Ответственность:

- Работа с PostgreSQL.
- Работа с Redis.
- Реализация репозиториев.
- Интеграции с внешней инфраструктурой.

Инфраструктурный слой не должен принимать бизнес-решения.

## Legacy Execution Modules

Следующие каталоги относятся к первоначальной архитектуре единого AI Service:

- src/graph/
- src/llm/
- src/worker/
- src/orchestration/langgraph/

Новая исполнительная логика в этих каталогах не реализуется.

Worker Runtime, LangGraph, LLM Gateway, Analytics Tools и Answer Reviewer создаются в отдельном проекте ai_worker_service.

Неиспользуемые модули и зависимости удаляются в рамках отдельной задачи после проверки существующих импортов и тестов.

## src/security/

Предназначен для механизмов безопасности, авторизации, проверки межсервисных запросов и изоляции данных пользователей.

## src/observability/

Ответственность:

- Структурированное логирование.
- Управление логгерами.
- Диагностика приложения.
- Планируемая трассировка.
- Планируемые метрики.

Используй существующую реализацию логирования.

## Architecture Decision Records

- [ADR Registry](adr/README.md)

Accepted ADR определяют обязательные архитектурные
решения для реализации AI Service V2.

Proposed ADR требуют согласования перед реализацией
зависимых компонентов.

## Failure Model

- [Failure Model — A-05](architecture/failure-model.md)
- [Failure Test Matrix](architecture/failure-test-matrix.md)

Все компоненты AI Service должны соблюдать
согласованные timeout, retry, recovery,
cancellation и error handling policies.

Failure Test Matrix определяет обязательные
аварийные сценарии будущего тестирования.

Наличие сценария в матрице не означает,
что соответствующий тест уже реализован.

## Architecture Documentation

### Stage A

| Task | Document                                                   |
| ---- | ---------------------------------------------------------- |
| A-01 | [Architecture Overview](architecture/overview.md)          |
| A-02 | [Research Lifecycle](architecture/research-lifecycle.md)   |
| A-03 | [Capacity Model and SLO](architecture/capacity-model.md)   |
| A-04 | [Architecture Decision Records](adr/README.md)             |
| A-05 | [Failure Model](architecture/failure-model.md)             |
| A-05 | [Failure Test Matrix](architecture/failure-test-matrix.md) |
| A-06 | [Definition of Done](architecture/definition-of-done.md)   |
| A-06 | [Acceptance Matrix](architecture/acceptance-matrix.md)     |

### Mandatory Development Rules

Все задачи реализуются согласно:

- Architecture Overview.
- Research Lifecycle.
- Capacity Model.
- Accepted ADR.
- Failure Model.
- Definition of Done.

Acceptance Matrix определяет критерии приёмки.

Failure Test Matrix определяет обязательные
сценарии аварийного тестирования.

PLANNED requirements не считаются выполненными.

Production Readiness подтверждается
только фактическими проверками.

## Stage B — Infrastructure

- [Python Runtime — B-01](architecture/runtime.md)
- [Configuration — B-02](architecture/configuration.md)
- [Structured Logging — B-03](architecture/logging.md)
- [Infrastructure — B-04](architecture/infrastructure.md)
- [gRPC Server — B-05](architecture/grpc-server.md)
- [Deployment — B-06](architecture/deployment.md)

## Stage C — Application API

- [AI gRPC Contract — C-01](architecture/ai-grpc-contract.md)
- [Request Identity — C-02](architecture/identity.md)
- [Request Validation — C-03](architecture/request-validation.md)
- [Error Mapping — C-04](architecture/error-mapping.md)
- [gRPC Handlers — C-05](architecture/grpc-handlers.md)
- [gRPC Security — C-06](architecture/grpc-security.md)

## Stage D — Research Domain

- [Research Domain — D-01](architecture/research-domain.md)
- [Research Registry — D-02](architecture/research-registry.md)
- [Capacity Registry — D-03](architecture/capacity-registry.md)
- [Research Artifacts — D-04](architecture/research-artifacts.md)
- [Research Repository and Unit of Work — D-05](architecture/research-repository.md)
- [Durable StartResearch — D-06](architecture/start-research.md)
- [Admission Control — D-07](architecture/admission-control.md)

## Stage Architecture to V3.0

- [Scheduling Domain v3.0](architecture/scheduling.md)
- [Sharded Capacity v3.0](architecture/shard-capacity.md)
- [Worker Lease v3.0](architecture/worker-lease.md)
- [Security v3.0](architecture/security.md)


## Stage E
- [Scheduler - E-02](architecture/scheduler.md)
