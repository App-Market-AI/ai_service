# AI Service V2 — Deployment

## Document Information

- Task: B-06
- Specification: 1.1
- Status: Proposed

## Runtime

AI Service использует Python 3.14.

Зависимости управляются через Poetry.

Версии Python-зависимостей фиксируются
в poetry.lock.

## Docker Build

Используется multi-stage Dockerfile.

Build stages:

- base
- production-deps
- contracts-builder
- run

Production runtime не содержит
необязательных development tools.

## Protobuf

Исходные protobuf-контракты находятся в:

    contracts/shared/proto/

Bindings генерируются во время Docker Build.

Локальные generated-файлы не используются
при сборке production image.

Версия контрактов определяется Git Submodule.

## Processes

Целевая архитектура:

- AI API.
- AI Worker.
- AI Sweeper.
- Migration Process.

На B-06 реализуется запуск AI API
и Migration Process.

Worker и Sweeper добавляются после
реализации соответствующих entrypoints.

## Container Security

AI API запускается от non-root пользователя.

UID:

    10001

API container использует read-only filesystem.

Дополнительные Linux capabilities отключены.

## Networks

appmarket-network:

    Общая сеть микросервисов AppMarketAI.

ai-internal-network:

    Внутренняя инфраструктура AI Service.

PostgreSQL и Redis не подключаются
к общей сети микросервисов.

## Local Ports

PostgreSQL:

    15432 -> 5432

Redis:

    16379 -> 6379

gRPC:

    40003 -> 40003

Host ports публикуются на loopback address.

## Migrations

Миграции выполняются отдельным контейнером.

Команда:

    python -m alembic upgrade head

AI API зависит от успешного
завершения migration container.

## Health

Поддерживаются:

- liveness.
- readiness.

Docker Compose использует readiness.

Production healthcheck policy
для Docker Swarm определяется отдельно.

## Logging

Container logs направляются в stdout.

Production logs используют JSON.

## Graceful Shutdown

Контейнер получает SIGTERM.

Application Lifespan закрывает:

1. gRPC Server.
2. Health Monitor в рамках остановки сервера.
3. PostgreSQL connections.
4. Другие принадлежащие процессу ресурсы.

Лимит остановки контейнера:

    60 seconds

## Local Quality Gate

GitHub Actions не используется.

Локальные проверки:

    make verify-fast

Полная проверка:

    make verify

Проверка Docker runtime:

    make docker-runtime-check

Smoke test:

    make docker-smoke

## Persistent Data

PostgreSQL и Redis используют named volumes.

Обычная остановка приложения
не удаляет данные.

## Known Limitations

- Worker entrypoint ещё не реализован.
- Sweeper entrypoint ещё не реализован.
- Production secrets management
  реализуется отдельной задачей.
- Docker Swarm deployment не реализован.
- Docker base images пока не закреплены digest.
- Local quality gate не является
  обязательной серверной проверкой Git.

## Related ADR

- ADR-001
- ADR-002
- ADR-007
- ADR-015
- ADR-017
