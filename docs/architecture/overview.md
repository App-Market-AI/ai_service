# AI Service V2 — Architecture Overview

## 1. Document Information

- Project: AppMarketAI
- Service: ai_service
- Architecture version: 2.0
- Specification version: 1.1
- Task: A-01
- Status: Proposed

Документ определяет архитектурные границы AI Service,
ответственность компонентов и обязательные правила разработки.

Запланированные компоненты не считаются реализованными
до прохождения соответствующего Definition of Done.

## 2. Service Purpose

AI Service — асинхронный микросервис, предназначенный
для выполнения аналитических исследований рынка
мобильных приложений.

Основные сценарии MVP:

1. Review Analysis.
2. Summary Analysis.
3. Competitor Analysis.
4. Trend Analysis.

AI Service отвечает за:

- Приём запросов на исследования.
- Управление жизненным циклом исследований.
- Планирование и выполнение исследований.
- Оркестрацию AI-агентов.
- Получение аналитических данных.
- Проверку источников.
- Формирование аналитических ответов.
- Проверку достоверности ответов.
- Контроль расходов LLM.
- Хранение результатов исследований.
- Восстановление после отказов.

AI Service не является владельцем исходных
аналитических данных мобильных приложений.

## 3. Technology Stack

- Python 3.14.
- Poetry.
- Pydantic.
- Pydantic Settings.
- gRPC.
- Protocol Buffers.
- PostgreSQL.
- SQLAlchemy Async.
- asyncpg.
- Alembic.
- Redis.
- LangGraph.
- LangChain Core.
- HTTPX.
- OpenRouter.
- Structlog.
- OpenTelemetry.
- LangSmith.
- Prometheus.
- Pytest.
- Ruff.
- Mypy.
- Docker Compose.
- Docker Swarm.

Фактические версии зависимостей определяются
pyproject.toml и poetry.lock.

Наличие технологии в архитектуре не означает,
что соответствующий компонент уже реализован.

## 4. Microservice Boundaries

### 4.1. Backend Service

Backend Service является внешней точкой входа
для пользовательских операций.

Ответственность:

- Аутентификация пользователей.
- Авторизация пользователей.
- Проверка членства в организациях.
- Управление подписками.
- Управление пользовательским балансом.
- Проверка доступных лимитов.
- Передача запросов в AI Service.
- Получение результатов исследований.
- Финансовый учёт на уровне пользователя.

Backend Service передаёт AI Service:

- request_id.
- tenant_id.
- user_id.
- query.
- limits.

Backend Service не обращается напрямую
к PostgreSQL AI Service.

### 4.2. AI Service

AI Service отвечает за выполнение исследования
и контроль его жизненного цикла.

Ответственность:

- Durable Research Queue.
- Research State Machine.
- Admission Control.
- Scheduler.
- Worker Runtime.
- Sweeper.
- AI Agents.
- Analytics Tools.
- LLM Gateway.
- Evidence Verification.
- Result Validation.
- Answer Reviewer.
- Run Events.
- Per-run Budget.

AI Service не отвечает за:

- Регистрацию пользователей.
- Управление пользовательскими сессиями.
- Управление организациями.
- Управление подписками.
- Сбор данных Google Play.
- Генерацию embeddings для отзывов.
- Хранение исходного каталога приложений.
- Хранение исходной базы отзывов.
- Расчёт рыночной статистики вместо Analytics Service.

### 4.3. Analytics Service

Analytics Service является владельцем
аналитических данных платформы.

Ответственность:

- Каталог мобильных приложений.
- Поиск приложений.
- Метаданные приложений.
- Поиск потенциальных конкурентов.
- Семантический поиск отзывов.
- Проверка опубликованных версий отзывов.
- Агрегированные метрики.
- Временные ряды.
- Data Version.

AI Service взаимодействует с Analytics Service
исключительно через gRPC.

Прямое подключение к PostgreSQL Analytics Service,
ClickHouse и Qdrant запрещено.

## 5. Component Architecture

AI Service состоит из трёх независимых процессов:

1. ai-api.
2. ai-worker.
3. ai-sweeper.

Все процессы:

- Используют один репозиторий.
- Собираются из одного Docker Image.
- Используют совместимую версию схемы PostgreSQL.
- Имеют независимые точки входа.
- Имеют собственный lifecycle инфраструктуры.
- Могут независимо масштабироваться.

PostgreSQL является authoritative источником
состояния исследований.

Redis не является authoritative источником
состояния исследований.

### Component Diagram

```mermaid
flowchart TD
    Backend[Backend Service]

    API[AI API]
    Worker[AI Worker]
    Sweeper[AI Sweeper]

    PG[(AI PostgreSQL)]
    Redis[(Redis)]

    Graph[LangGraph Runtime]
    AnalyticsClient[Analytics Client]
    Gateway[LLM Gateway]

    Analytics[Analytics Service]
    OpenRouter[OpenRouter]

    Backend -->|gRPC| API

    API --> PG
    Worker --> PG
    Sweeper --> PG

    Worker --> Graph

    Graph --> AnalyticsClient
    Graph --> Gateway

    AnalyticsClient --> Analytics
    AnalyticsClient --> Redis

    Gateway --> OpenRouter
    Gateway --> PG
    Gateway --> Redis
```

## Scaling Principles

Подробные расчёты ёмкости, SLO, ограничения
внешних зависимостей и стратегия масштабирования:

[Capacity Model](capacity-model.md)

## Architecture Decisions

Архитектурные решения находятся в:

[ADR Registry](../adr/README.md)

Новые компоненты должны соответствовать
актуальным Accepted ADR.

При конфликте между существующим кодом
и архитектурным решением необходимо
явно определить migration plan.

## Failure Handling

Обработка отказов определяется следующими документами:

- [Failure Model](failure-model.md)
- [Failure Test Matrix](failure-test-matrix.md)

Компоненты не должны самостоятельно определять
противоречащие друг другу retry policies.

Потеря Worker ownership запрещает обычные
worker-owned mutations.

Неопределённые LLM-операции не повторяются
без подтверждения безопасного исхода.

PostgreSQL остаётся authoritative источником
состояния исследования при любых отказах.
