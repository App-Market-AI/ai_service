.DEFAULT_GOAL := help

SHELL := /bin/bash

ROOT_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))

POETRY ?= poetry
PYTEST_EXTRA_ARGS ?=
PYTHON_VERSION ?= python3.14

PYTHONPATH := $(ROOT_DIR):$(ROOT_DIR)/src/generated

export PYTHONPATH


# ============================================================
# Application
# ============================================================

PROJECT_NAME := appmarket-ai
NETWORK_NAME := appmarket-network

SERVICE := ai-service
MIGRATION_SERVICE := migrate

POSTGRES_SERVICE := ai-postgres
REDIS_SERVICE := ai-redis

INFRA_SERVICES := $(POSTGRES_SERVICE) $(REDIS_SERVICE)


# ============================================================
# Docker
# ============================================================

ENV_FILE := $(ROOT_DIR)/.env

COMPOSE_FILE := $(ROOT_DIR)/docker/app/docker-compose.yml

COMPOSE := docker compose \
	--project-name $(PROJECT_NAME) \
	--env-file "$(ENV_FILE)" \
	-f "$(COMPOSE_FILE)"

DOCKER_WAIT_TIMEOUT ?= 120


# ============================================================
# Alembic
# ============================================================

ALEMBIC := $(POETRY) run alembic

REVISION ?= head
DOWN_REVISION ?= -1
MESSAGE ?=


# ============================================================
# Protobuf Contracts
# ============================================================

CONTRACTS_DIR := $(ROOT_DIR)/contracts/shared

PROTO_DIR := $(CONTRACTS_DIR)/proto

GENERATED_DIR := $(ROOT_DIR)/src/generated

CONTRACTS_VERSION ?=


# ============================================================
# gRPC
# ============================================================

GRPC_ADDRESS ?= 127.0.0.1:40003

GRPC_HEALTH_TIMEOUT ?= 2


# ============================================================
# Integration Test Infrastructure
# ============================================================

INFRA_TEST_PROJECT_NAME := appmarket-ai-test

INFRA_TEST_COMPOSE_FILE := \
	$(ROOT_DIR)/docker/test/docker-compose.infrastructure.yml

INFRA_TEST_COMPOSE := docker compose \
	--project-name $(INFRA_TEST_PROJECT_NAME) \
	-f "$(INFRA_TEST_COMPOSE_FILE)"

TEST_POSTGRES_SERVICE := ai-test-postgres
TEST_REDIS_SERVICE := ai-test-redis

TEST_POSTGRES_HOST := 127.0.0.1
TEST_POSTGRES_PORT := 25432
TEST_POSTGRES_DB := ai_test
TEST_POSTGRES_USER := ai_test
TEST_POSTGRES_PASSWORD := ai_test_password

TEST_REDIS_HOST := 127.0.0.1
TEST_REDIS_PORT := 26379

TEST_ENV := \
	APP_ENV=testing \
	APP_ROLE=api \
	POSTGRES_HOST=$(TEST_POSTGRES_HOST) \
	POSTGRES_PORT=$(TEST_POSTGRES_PORT) \
	POSTGRES_DB=$(TEST_POSTGRES_DB) \
	POSTGRES_USER=$(TEST_POSTGRES_USER) \
	POSTGRES_PASSWORD=$(TEST_POSTGRES_PASSWORD) \
	POSTGRES_ECHO=false \
	REDIS_HOST=$(TEST_REDIS_HOST) \
	REDIS_PORT=$(TEST_REDIS_PORT) \
	LLM_ENABLED=false \
	GRAPH_ENABLED=false \
	ANALYTICS_CLIENT_ENABLED=false \
	LANGSMITH_TRACING=false \
	OTEL_ENABLED=false \
	LOG_JSON=true


# ============================================================
# General
# ============================================================

.PHONY: help
help: ## Показать список доступных команд
	@echo ""
	@echo "AppMarketAI — AI Service"
	@echo "============================================================"
	@echo ""
	@awk 'BEGIN {FS = ":.*## "} \
		/^[a-zA-Z0-9_-]+:.*## / { \
			printf "  \033[36m%-34s\033[0m %s\n", $$1, $$2 \
		}' $(MAKEFILE_LIST)
	@echo ""


.PHONY: init
init: ## Первоначальная подготовка проекта
	$(MAKE) contracts-init
	$(MAKE) install-dev
	$(MAKE) contracts-regenerate
	$(MAKE) network


.PHONY: install
install: install-dev ## Установить зависимости разработки


.PHONY: install-dev
install-dev: ## Установить production и development зависимости
	$(POETRY) sync --no-root --with dev


.PHONY: install-production
install-production: ## Установить только production зависимости
	$(POETRY) sync --no-root --only main


.PHONY: python-env
python-env: ## Выбрать Python Runtime
	$(POETRY) env use $(PYTHON_VERSION)


.PHONY: lock
lock: ## Обновить poetry.lock
	$(POETRY) lock


.PHONY: lock-check
lock-check: ## Проверить актуальность poetry.lock
	$(POETRY) check --lock


.PHONY: check-lock
check-lock: lock-check ## Проверить актуальность poetry.lock


.PHONY: run
run: ## Запустить AI API локально
	APP_ROLE=api $(POETRY) run python -m src.main_api


.PHONY: run-api
run-api: run ## Запустить AI API локально


# ============================================================
# Python Runtime
# ============================================================

.PHONY: runtime-info
runtime-info: ## Информация о Python и Poetry
	$(POETRY) --version
	$(POETRY) run python --version
	$(POETRY) env info


.PHONY: check-runtime
check-runtime: ## Проверить production runtime
	$(POETRY) run python scripts/check_runtime.py


.PHONY: check-runtime-dev
check-runtime-dev: ## Проверить runtime и development зависимости
	$(POETRY) run python scripts/check_runtime.py --with-dev


.PHONY: test-runtime
test-runtime: ## Запустить тесты Python Runtime
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/runtime/ \
		-v


.PHONY: check-runtime-all
check-runtime-all: ## Полная проверка Python Runtime
	$(MAKE) lock-check
	$(MAKE) check-runtime-dev
	$(MAKE) test-runtime


.PHONY: audit-dependencies
audit-dependencies: ## Проверить зависимости на уязвимости
	$(POETRY) run python -m pip_audit \
		--local \
		--strict


.PHONY: dependencies
dependencies: ## Показать дерево зависимостей
	$(POETRY) show --tree


# ============================================================
# Configuration — B-02
# ============================================================

.PHONY: check-config
check-config: ## Проверить конфигурацию приложения
	$(POETRY) run python -c \
		"from src.core import settings; print('Configuration valid:', settings.APP_ROLE)"


.PHONY: test-config
test-config: ## Запустить тесты конфигурации
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/core/test_config.py \
		-v


# ============================================================
# Architecture — Stage A
# ============================================================

.PHONY: test-architecture
test-architecture: ## Проверить архитектурные ограничения
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/architecture/ \
		-v


.PHONY: test-research-lifecycle
test-research-lifecycle: ## Проверить жизненный цикл Research
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/ \
		-v


.PHONY: capacity-model
capacity-model: ## Рассчитать ёмкость AI Service
	$(POETRY) run python scripts/capacity_model.py


.PHONY: test-capacity-model
test-capacity-model: ## Проверить Capacity Model
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/architecture/test_capacity_model.py \
		-v


.PHONY: test-adr
test-adr: ## Проверить Architecture Decision Records
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/architecture/test_adr_documents.py \
		-v


.PHONY: test-failure-model
test-failure-model: ## Проверить Failure Model
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/architecture/test_failure_model.py \
		-v


.PHONY: test-definition-of-done
test-definition-of-done: ## Проверить Definition of Done
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/architecture/test_definition_of_done.py \
		-v


.PHONY: check-stage-a
check-stage-a: ## Полная проверка архитектурного этапа A
	$(POETRY) run ruff check \
		src/domain/research/ \
		scripts/capacity_model.py \
		tests/unit/architecture/ \
		tests/unit/domain/research/
	$(POETRY) run ruff format --check \
		src/domain/research/ \
		scripts/capacity_model.py \
		tests/unit/architecture/ \
		tests/unit/domain/research/
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/architecture/ \
		tests/unit/domain/research/ \
		-v


# ============================================================
# Structured Logging — B-03
# ============================================================

.PHONY: test-logging
test-logging: ## Запустить тесты структурированного логирования
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/observability/ \
		-v


.PHONY: check-logging
check-logging: ## Полная проверка логирования
	$(POETRY) run ruff check \
		src/observability/ \
		tests/unit/observability/
	$(POETRY) run ruff format --check \
		src/observability/ \
		tests/unit/observability/
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/observability/ \
		-q


# ============================================================
# Protobuf Contracts
# ============================================================

.PHONY: contracts-init
contracts-init: ## Инициализировать Git Submodule контрактов
	git submodule update --init --recursive -- contracts/shared


.PHONY: contracts-install
contracts-install: contracts-init ## Установить инструменты генерации
	$(POETRY) install --with dev --no-root


.PHONY: contracts-update
contracts-update: contracts-init ## Обновить версию контрактов
	@test -n "$(CONTRACTS_VERSION)" || \
		(echo "Specify CONTRACTS_VERSION"; exit 1)
	git -C "$(CONTRACTS_DIR)" fetch --tags
	git -C "$(CONTRACTS_DIR)" checkout \
		--detach "$(CONTRACTS_VERSION)"


.PHONY: contracts-version
contracts-version: ## Показать текущую версию контрактов
	git -C "$(CONTRACTS_DIR)" describe --tags --always
	git -C "$(CONTRACTS_DIR)" rev-parse HEAD


.PHONY: contracts-check
contracts-check: ## Проверить компиляцию protobuf-контрактов
	@set -e; \
	TMP_DIR="$$(mktemp -d)"; \
	trap 'rm -rf -- "$$TMP_DIR"' EXIT; \
	$(POETRY) run python scripts/generate_contracts.py \
		--proto-dir "$(PROTO_DIR)" \
		--output-dir "$$TMP_DIR"


.PHONY: contracts-build
contracts-build: ## Собрать protobuf descriptor set
	$(MAKE) -C "$(CONTRACTS_DIR)" build


.PHONY: contracts-generate
contracts-generate: ## Сгенерировать Python protobuf и gRPC bindings
	$(POETRY) run python scripts/generate_contracts.py \
		--proto-dir "$(PROTO_DIR)" \
		--output-dir "$(GENERATED_DIR)"


.PHONY: contracts-clean
contracts-clean: ## Удалить сгенерированные protobuf bindings
	@test "$(GENERATED_DIR)" = "$(ROOT_DIR)/src/generated"
	rm -rf -- "$(GENERATED_DIR)"


.PHONY: contracts-regenerate
contracts-regenerate: ## Полностью перегенерировать protobuf bindings
	$(MAKE) contracts-clean
	$(MAKE) contracts-generate


.PHONY: contracts-info
contracts-info: ## Показать конфигурацию protobuf
	@echo "ROOT_DIR:          $(ROOT_DIR)"
	@echo "CONTRACTS_DIR:     $(CONTRACTS_DIR)"
	@echo "PROTO_DIR:         $(PROTO_DIR)"
	@echo "GENERATED_DIR:     $(GENERATED_DIR)"
	@echo "CONTRACTS_VERSION: $(CONTRACTS_VERSION)"
	@echo "PYTHON:            $$($(POETRY) env info --executable)"


# ============================================================
# Alembic — Local Migrations
# ============================================================

.PHONY: migration-create
migration-create: postgres-up ## Создать новую миграцию
	@test -n "$(MESSAGE)" || \
		(echo 'Specify MESSAGE="migration description"'; exit 1)
	$(ALEMBIC) revision \
		--autogenerate \
		-m "$(MESSAGE)"


.PHONY: migration-up
migration-up: postgres-up ## Применить миграции PostgreSQL
	$(ALEMBIC) upgrade \
		"$(or $(strip $(REVISION)),head)"


.PHONY: migration-down
migration-down: postgres-up ## Откатить миграции PostgreSQL
	$(ALEMBIC) downgrade "$(DOWN_REVISION)"


.PHONY: migration-current
migration-current: postgres-up ## Показать текущую ревизию
	$(ALEMBIC) current


.PHONY: migration-history
migration-history: ## Показать историю миграций
	$(ALEMBIC) history


.PHONY: migration-heads
migration-heads: ## Показать последние ревизии
	$(ALEMBIC) heads


.PHONY: migration-check
migration-check: postgres-up ## Проверить соответствие моделей и БД
	$(ALEMBIC) check


# ============================================================
# PostgreSQL
# ============================================================

.PHONY: postgres-up
postgres-up: network ## Запустить PostgreSQL
	$(COMPOSE) up \
		-d \
		--wait \
		--wait-timeout $(DOCKER_WAIT_TIMEOUT) \
		$(POSTGRES_SERVICE)


.PHONY: postgres-down
postgres-down: ## Остановить PostgreSQL
	$(COMPOSE) stop $(POSTGRES_SERVICE)


.PHONY: postgres-restart
postgres-restart: ## Перезапустить PostgreSQL
	$(COMPOSE) restart $(POSTGRES_SERVICE)


.PHONY: postgres-logs
postgres-logs: ## Показать логи PostgreSQL
	$(COMPOSE) logs \
		-f \
		--tail=100 \
		$(POSTGRES_SERVICE)


.PHONY: postgres-ping
postgres-ping: ## Проверить доступность PostgreSQL
	$(COMPOSE) exec -T $(POSTGRES_SERVICE) \
		sh -c 'pg_isready -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'


.PHONY: postgres-shell
postgres-shell: ## Открыть PostgreSQL Shell
	$(COMPOSE) exec $(POSTGRES_SERVICE) \
		sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'


.PHONY: postgres-tables
postgres-tables: ## Показать список таблиц PostgreSQL
	$(COMPOSE) exec -T $(POSTGRES_SERVICE) \
		sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "\dt"'


.PHONY: postgres-connections
postgres-connections: ## Показать активные подключения PostgreSQL
	$(COMPOSE) exec -T $(POSTGRES_SERVICE) \
		sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" \
			-c "SELECT datname, application_name, state, COUNT(*) FROM pg_stat_activity GROUP BY 1, 2, 3 ORDER BY 4 DESC;"'


# ============================================================
# Redis
# ============================================================

.PHONY: redis-up
redis-up: network ## Запустить Redis
	$(COMPOSE) up \
		-d \
		--wait \
		--wait-timeout $(DOCKER_WAIT_TIMEOUT) \
		$(REDIS_SERVICE)


.PHONY: redis-down
redis-down: ## Остановить Redis
	$(COMPOSE) stop $(REDIS_SERVICE)


.PHONY: redis-restart
redis-restart: ## Перезапустить Redis
	$(COMPOSE) restart $(REDIS_SERVICE)


.PHONY: redis-logs
redis-logs: ## Показать логи Redis
	$(COMPOSE) logs \
		-f \
		--tail=100 \
		$(REDIS_SERVICE)


.PHONY: redis-ping
redis-ping: ## Проверить доступность Redis
	$(COMPOSE) exec -T $(REDIS_SERVICE) \
		sh -c 'REDISCLI_AUTH="$$REDIS_PASSWORD" redis-cli ping | grep -qx PONG'
	@echo "Redis: PONG"


.PHONY: redis-shell
redis-shell: ## Открыть Redis CLI
	$(COMPOSE) exec $(REDIS_SERVICE) \
		sh -c 'REDISCLI_AUTH="$$REDIS_PASSWORD" redis-cli'


.PHONY: redis-info
redis-info: ## Показать информацию о Redis
	$(COMPOSE) exec -T $(REDIS_SERVICE) \
		sh -c 'REDISCLI_AUTH="$$REDIS_PASSWORD" redis-cli INFO'


# ============================================================
# Docker Network
# ============================================================

.PHONY: network
network: ## Создать общую Docker-сеть
	@docker network inspect "$(NETWORK_NAME)" >/dev/null 2>&1 || \
		docker network create "$(NETWORK_NAME)"


.PHONY: network-info
network-info: ## Показать информацию об общей Docker-сети
	docker network inspect "$(NETWORK_NAME)"


# ============================================================
# Docker Compose
# ============================================================

.PHONY: config
config: ## Проверить конфигурацию Docker Compose
	$(COMPOSE) config --quiet


.PHONY: pull
pull: ## Скачать образы инфраструктуры
	$(COMPOSE) --parallel 1 pull \
		--policy missing \
		$(INFRA_SERVICES)


.PHONY: images
images: ## Показать Docker Images проекта
	$(COMPOSE) images


.PHONY: build
build: lock-check config ## Собрать Docker Image
	$(COMPOSE) build $(SERVICE)


.PHONY: rebuild
rebuild: lock-check config ## Собрать Docker Image без кеша
	$(COMPOSE) build \
		--no-cache \
		$(SERVICE)


.PHONY: up
up: ## Собрать и запустить все контейнеры
	$(MAKE) network
	$(MAKE) pull
	$(MAKE) build
	$(COMPOSE) up \
		-d \
		--wait \
		--wait-timeout $(DOCKER_WAIT_TIMEOUT) \
		--no-build \
		--pull never


.PHONY: down
down: ## Остановить контейнеры с сохранением данных
	$(COMPOSE) down


.PHONY: restart
restart: ## Перезапустить AI API
	$(COMPOSE) restart $(SERVICE)


.PHONY: update
update: ## Пересобрать и обновить AI Service
	$(MAKE) network
	$(MAKE) pull
	$(MAKE) build
	$(COMPOSE) up \
		-d \
		--wait \
		--wait-timeout $(DOCKER_WAIT_TIMEOUT) \
		--no-build \
		--pull never


.PHONY: stop
stop: ## Остановить все контейнеры
	$(COMPOSE) stop


.PHONY: start
start: network ## Запустить существующие контейнеры
	$(COMPOSE) start


.PHONY: ps
ps: ## Показать состояние всех контейнеров
	$(COMPOSE) ps -a


.PHONY: logs
logs: ## Показать логи AI API
	$(COMPOSE) logs \
		-f \
		--tail=100 \
		$(SERVICE)


.PHONY: logs-all
logs-all: ## Показать логи всех контейнеров
	$(COMPOSE) logs \
		-f \
		--tail=100


.PHONY: migration-logs
migration-logs: ## Показать логи migration container
	$(COMPOSE) logs \
		--tail=100 \
		$(MIGRATION_SERVICE)


.PHONY: shell
shell: ## Открыть shell внутри AI API
	$(COMPOSE) exec $(SERVICE) /bin/sh


.PHONY: infra-up
infra-up: network ## Запустить PostgreSQL и Redis
	$(COMPOSE) up \
		-d \
		--wait \
		--wait-timeout $(DOCKER_WAIT_TIMEOUT) \
		$(INFRA_SERVICES)


.PHONY: infra-down
infra-down: ## Остановить PostgreSQL и Redis
	$(COMPOSE) stop $(INFRA_SERVICES)


.PHONY: infra-logs
infra-logs: ## Показать логи инфраструктуры
	$(COMPOSE) logs \
		-f \
		--tail=100 \
		$(INFRA_SERVICES)


.PHONY: clean
clean: ## Удалить контейнеры без удаления данных
	$(COMPOSE) down


.PHONY: reset-data
reset-data: ## Удалить все локальные данные AI Service
	@test "$(CONFIRM)" = "DELETE_AI_DATA" || \
		(echo "Use CONFIRM=DELETE_AI_DATA to confirm"; exit 1)
	$(COMPOSE) down --volumes


# ============================================================
# Docker Migrations
# ============================================================

.PHONY: docker-migration-up
docker-migration-up: postgres-up ## Применить миграции внутри Docker
	$(COMPOSE) run --rm --no-deps \
		$(MIGRATION_SERVICE) \
		python -m alembic upgrade \
		"$(or $(strip $(REVISION)),head)"


.PHONY: docker-migration-current
docker-migration-current: postgres-up ## Проверить текущую ревизию внутри Docker
	$(COMPOSE) run --rm --no-deps \
		$(MIGRATION_SERVICE) \
		python -m alembic current


.PHONY: docker-migration-check
docker-migration-check: postgres-up ## Проверить миграции внутри Docker
	$(COMPOSE) run --rm --no-deps \
		$(MIGRATION_SERVICE) \
		python -m alembic check


# ============================================================
# Test Infrastructure — B-04
# ============================================================

.PHONY: test-infrastructure-up
test-infrastructure-up: ## Запустить тестовые PostgreSQL и Redis
	$(INFRA_TEST_COMPOSE) up \
		-d \
		--wait \
		--wait-timeout $(DOCKER_WAIT_TIMEOUT)


.PHONY: test-infrastructure-down
test-infrastructure-down: ## Остановить тестовую инфраструктуру
	$(INFRA_TEST_COMPOSE) down


.PHONY: test-infrastructure-logs
test-infrastructure-logs: ## Показать логи тестовой инфраструктуры
	$(INFRA_TEST_COMPOSE) logs \
		--tail=100


.PHONY: test-infrastructure-ps
test-infrastructure-ps: ## Показать состояние тестовых контейнеров
	$(INFRA_TEST_COMPOSE) ps -a


.PHONY: postgres-test-init
postgres-test-init: ## Запустить изолированную тестовую БД
	$(INFRA_TEST_COMPOSE) up \
		-d \
		--wait \
		--wait-timeout $(DOCKER_WAIT_TIMEOUT) \
		$(TEST_POSTGRES_SERVICE)


.PHONY: postgres-test-migrate
postgres-test-migrate: postgres-test-init ## Применить миграции тестовой БД
	$(TEST_ENV) $(ALEMBIC) upgrade head


.PHONY: postgres-test-check
postgres-test-check: postgres-test-init ## Проверить модели тестовой БД
	$(TEST_ENV) $(ALEMBIC) check


.PHONY: postgres-test-shell
postgres-test-shell: postgres-test-init ## Открыть shell тестовой БД
	$(INFRA_TEST_COMPOSE) exec \
		$(TEST_POSTGRES_SERVICE) \
		psql \
		-U "$(TEST_POSTGRES_USER)" \
		-d "$(TEST_POSTGRES_DB)"


# ============================================================
# Infrastructure Tests — B-04
# ============================================================

.PHONY: test-infrastructure-unit
test-infrastructure-unit: ## Unit-тесты PostgreSQL, Redis и Lifespan
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/infrastructure/ \
		tests/unit/core/test_lifespan.py \
		-v


.PHONY: test-infrastructure-integration
test-infrastructure-integration: test-infrastructure-up ## Integration-тесты PostgreSQL и Redis
	$(TEST_ENV) \
		RUN_INFRASTRUCTURE_TESTS=1 \
		$(POETRY) run pytest \
			tests/integration/infrastructure/ \
			-v


.PHONY: test-infrastructure
test-infrastructure: ## Все тесты инфраструктуры
	$(MAKE) test-infrastructure-unit
	$(MAKE) test-infrastructure-integration


# ============================================================
# gRPC Diagnostics — B-05
# ============================================================

.PHONY: grpc-health
grpc-health: grpc-readiness ## Проверить доступность AI API


.PHONY: grpc-liveness
grpc-liveness: ## Проверить liveness AI Service
	$(POETRY) run python -m src.healthcheck \
		--service liveness \
		--timeout $(GRPC_HEALTH_TIMEOUT)


.PHONY: grpc-readiness
grpc-readiness: ## Проверить readiness AI Service
	$(POETRY) run python -m src.healthcheck \
		--service readiness \
		--timeout $(GRPC_HEALTH_TIMEOUT)


.PHONY: grpc-services
grpc-services: ## Показать зарегистрированные gRPC-сервисы
	grpcurl -plaintext \
		"$(GRPC_ADDRESS)" \
		list


.PHONY: grpc-info
grpc-info: ## Показать методы AI Service
	grpcurl -plaintext \
		"$(GRPC_ADDRESS)" \
		list ai.v1.AIService


.PHONY: grpc-describe
grpc-describe: ## Показать описание AI Service
	grpcurl -plaintext \
		"$(GRPC_ADDRESS)" \
		describe ai.v1.AIService


.PHONY: grpc-dependencies
grpc-dependencies: grpc-readiness ## Проверить общую готовность зависимостей


# ============================================================
# gRPC Tests — B-05
# ============================================================

.PHONY: test-grpc-unit
test-grpc-unit: ## Unit-тесты gRPC Server
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/presentation/grpc/ \
		-v


.PHONY: test-grpc-integration
test-grpc-integration: ## Integration-тесты gRPC Server
	$(TEST_ENV) $(POETRY) run pytest \
		tests/integration/test_grpc_server.py \
		tests/integration/test_grpc_interceptor.py \
		tests/integration/test_grpc_request_context.py \
		tests/integration/test_grpc_error_mapping.py \
		tests/integration/test_grpc_research_handlers.py \
		tests/integration/test_grpc_security.py \
		-v


.PHONY: test-grpc
test-grpc: ## Все gRPC-тесты
	$(MAKE) test-grpc-unit
	$(MAKE) test-grpc-integration


# ============================================================
# Code Quality
# ============================================================

.PHONY: lint
lint: ## Проверить Python-код через Ruff
	$(POETRY) run ruff check \
		src \
		tests \
		scripts \
		migrations


.PHONY: lint-fix
lint-fix: ## Исправить поддерживаемые Ruff ошибки
	$(POETRY) run ruff check \
		--fix \
		src \
		tests \
		scripts \
		migrations


.PHONY: format
format: ## Отформатировать Python-код
	$(POETRY) run ruff format \
		src \
		tests \
		scripts \
		migrations


.PHONY: format-check
format-check: ## Проверить форматирование Python-кода
	$(POETRY) run ruff format \
		--check \
		src \
		tests \
		scripts \
		migrations


.PHONY: typecheck
typecheck: ## Выполнить статический анализ типов
	$(POETRY) run mypy \
		--config-file pyproject.toml \
		-p src


.PHONY: check
check: ## Проверить линтер и форматирование
	$(MAKE) lint
	$(MAKE) format-check


# ============================================================
# Testing
# ============================================================

.PHONY: test
test: ## Запустить все текущие Unit и Integration Tests
	$(MAKE) test-unit
	$(MAKE) test-integration


.PHONY: test-unit

test-unit: ## Запустить все Unit Tests
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/ \
		-q --tb=short $(PYTEST_EXTRA_ARGS)


.PHONY: test-unit-verbose
test-unit-verbose: ## Запустить Unit Tests с подробным выводом
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/ \
		-v


.PHONY: test-integration

test-integration: test-infrastructure-up ## Запустить все Integration Tests
	$(TEST_ENV) \
		RUN_INFRASTRUCTURE_TESTS=1 \
		RUN_RESEARCH_MIGRATION_TESTS=1 \
		RUN_CAPACITY_TESTS=1 \
		RUN_RESEARCH_ARTIFACT_TESTS=1 \
		RUN_RESEARCH_REPOSITORY_TESTS=1 \
		RUN_START_RESEARCH_TESTS=1 \
		RUN_ADMISSION_TESTS=1 \
		RUN_SHARD_CAPACITY_MIGRATION_TESTS=1 \
		RUN_SHARD_CAPACITY_REPOSITORY_TESTS=1 \
		RUN_CAPACITY_REBALANCER_TESTS=1 \
		RUN_WORKER_LEASE_MIGRATION_TESTS=1 \
		RUN_WORKER_LEASE_CUTOVER_TESTS=1 \
		RUN_POSTGRES_SECURITY_ROLE_TESTS=1 \
		RUN_POSTGRES_REGISTRY_RLS_TESTS=1 \
		RUN_POSTGRES_CHILD_RLS_TESTS=1 \
		RUN_POSTGRES_TRANSACTION_SECURITY_TESTS=1 \
		RUN_POSTGRES_RUNTIME_POOL_TESTS=1 \
		RUN_POSTGRES_SCHEDULER_TESTS=1 \
		RUN_POSTGRES_CLAIM_TESTS=1 \
		RUN_POSTGRES_HEARTBEAT_TESTS=1 \
		RUN_POSTGRES_RECLAIM_TESTS=1 \
		RUN_POSTGRES_MULTIPROCESS_TESTS=1 \
		RUN_EXECUTION_GRPC_E2E_TESTS=1 \
		RUN_POSTGRES_FINALIZATION_TESTS=1 \
		RUN_FINALIZATION_GRPC_E2E_TESTS=1 \
		RUN_WORKER_EXECUTION_E2E_TESTS=1 \
		AI_WORKER_PROJECT_PATH="$(AI_WORKER_PROJECT_PATH)" \
		$(POETRY) run pytest \
		tests/integration/ \
		-q --tb=short $(PYTEST_EXTRA_ARGS)


.PHONY: test-coverage
test-coverage: ## Запустить Unit Tests с отчётом Coverage
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/ \
		--cov=src \
		--cov-report=term-missing \
		--cov-report=html \
		-q


.PHONY: test-coverage-xml
test-coverage-xml: ## Сформировать XML Coverage Report
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/ \
		--cov=src \
		--cov-report=term-missing \
		--cov-report=xml \
		-q


# ============================================================
# Docker Runtime Validation — B-06
# ============================================================

.PHONY: docker-runtime-check
docker-runtime-check: network ## Проверить production Docker Runtime
	$(COMPOSE) run --rm --no-deps \
		$(SERVICE) \
		python scripts/check_runtime.py

	$(COMPOSE) run --rm --no-deps \
		$(SERVICE) \
		python -c 'from ai.v1 import ai_service_pb2, ai_service_pb2_grpc; print("AI protobuf bindings: OK")'

	$(COMPOSE) run --rm --no-deps \
		$(SERVICE) \
		python -c 'import os; assert os.getuid() == 10001; print("Non-root runtime: OK")'

	$(COMPOSE) run --rm --no-deps \
		$(SERVICE) \
		python -c 'import importlib.metadata as m; installed = {d.metadata["Name"].lower() for d in m.distributions()}; forbidden = installed & {"pytest", "ruff", "mypy", "grpcio-tools", "poetry"}; assert not forbidden, forbidden; print("Production dependencies: OK")'


.PHONY: docker-health
docker-health: ## Проверить здоровье AI API внутри Docker
	$(COMPOSE) exec -T \
		$(SERVICE) \
		python -m src.healthcheck \
		--service liveness \
		--timeout $(GRPC_HEALTH_TIMEOUT)

	$(COMPOSE) exec -T \
		$(SERVICE) \
		python -m src.healthcheck \
		--service readiness \
		--timeout $(GRPC_HEALTH_TIMEOUT)


.PHONY: docker-smoke
docker-smoke: ## Проверить работающее Docker-развёртывание
	$(MAKE) docker-runtime-check
	$(MAKE) docker-health
	$(MAKE) docker-migration-current
	$(MAKE) docker-migration-check
	$(COMPOSE) ps -a


# ============================================================
# Local Quality Gates
# ============================================================

.PHONY: verify-fast
verify-fast: ## Быстрая проверка проекта без Docker
	$(MAKE) lock-check
	$(MAKE) check-runtime-dev
	$(MAKE) contracts-check
	$(MAKE) contracts-regenerate
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-unit


.PHONY: verify
verify: ## Полная локальная проверка проекта
	$(MAKE) verify-fast
	$(MAKE) test-integration
	$(MAKE) postgres-test-migrate
	$(MAKE) postgres-test-check
	$(MAKE) audit-dependencies


.PHONY: verify-docker
verify-docker: ## Полная проверка Docker-сборки и запуска
	$(MAKE) network
	$(MAKE) pull
	$(MAKE) rebuild
	$(COMPOSE) up \
		-d \
		--wait \
		--wait-timeout $(DOCKER_WAIT_TIMEOUT) \
		--no-build \
		--pull never
	$(MAKE) docker-smoke


.PHONY: verify-all
verify-all: ## Полная проверка проекта и Docker
	$(MAKE) verify
	$(MAKE) verify-docker


.PHONY: check-stage-b
check-stage-b: ## Полная проверка инфраструктурного этапа B
	$(MAKE) verify-all


# ============================================================
# Local Cache Cleanup
# ============================================================

.PHONY: clean-cache
clean-cache: ## Удалить локальные кеши Python и инструментов
	rm -rf -- \
		"$(ROOT_DIR)/.pytest_cache" \
		"$(ROOT_DIR)/.ruff_cache" \
		"$(ROOT_DIR)/.mypy_cache" \
		"$(ROOT_DIR)/htmlcov"

	find \
		"$(ROOT_DIR)/src" \
		"$(ROOT_DIR)/tests" \
		"$(ROOT_DIR)/scripts" \
		"$(ROOT_DIR)/migrations" \
		-type d \
		-name '__pycache__' \
		-prune \
		-exec rm -rf -- {} +

	rm -f -- \
		"$(ROOT_DIR)/.coverage" \
		"$(ROOT_DIR)/coverage.xml"

# ============================================================
# AI Protobuf Contract — C-01
# ============================================================

.PHONY: test-ai-contract
test-ai-contract: ## Проверить AI Service protobuf contract
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/contracts/test_ai_contract.py \
		tests/unit/contracts/test_ai_contract_compatibility.py \
		-v


.PHONY: test-contracts
test-contracts: ## Проверить все protobuf-контракты
	$(MAKE) contracts-check
	$(MAKE) contracts-regenerate
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/contracts/ \
		-v


.PHONY: check-ai-contract
check-ai-contract: ## Полная проверка контракта AI Service
	$(MAKE) test-contracts
	$(MAKE) test-grpc-integration


# ============================================================
# Request Context
# ============================================================

.PHONY: test-identity
test-identity: ## Проверить доменную Research Identity
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_identity.py \
		-v


.PHONY: test-request-context-unit
test-request-context-unit: ## Unit-тесты Request Context
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/presentation/grpc/test_request_context.py \
		-v


.PHONY: test-request-context-integration
test-request-context-integration: ## Integration-тесты Request Context
	$(TEST_ENV) $(POETRY) run pytest \
		tests/integration/test_grpc_request_context.py \
		-v


.PHONY: test-request-context
test-request-context: ## Все тесты Research Identity и Request Context
	$(MAKE) test-identity
	$(MAKE) test-request-context-unit
	$(MAKE) test-request-context-integration


.PHONY: check-request-context
check-request-context: ## Полная проверка C-02
	$(POETRY) run ruff check \
		src/domain/research/identity.py \
		src/presentation/grpc/interceptors/ \
		tests/unit/domain/research/test_identity.py \
		tests/unit/presentation/grpc/test_request_context.py \
		tests/integration/test_grpc_request_context.py
	$(MAKE) typecheck
	$(MAKE) test-request-context
	$(MAKE) test-grpc-integration


# ============================================================
# Request Validation
# ============================================================

.PHONY: test-research-limits
test-research-limits: ## Проверить Research Limits
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_limits.py \
		-v


.PHONY: test-research-dto
test-research-dto: ## Проверить Application DTO
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/application/schemas/ \
		-v


.PHONY: test-research-mapper
test-research-mapper: ## Проверить Protobuf Request Mapper
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/presentation/grpc/test_research_mapper.py \
		-v


.PHONY: test-request-validation-integration
test-request-validation-integration: ## Проверить валидацию через gRPC
	$(TEST_ENV) $(POETRY) run pytest \
		tests/integration/test_grpc_server.py \
		-k "invalid_research or explicit_zero_limits or invalid_watch_cursor" \
		-v


.PHONY: test-request-validation
test-request-validation: ## Все тесты Request Validation
	$(MAKE) test-research-limits
	$(MAKE) test-research-dto
	$(MAKE) test-research-mapper
	$(MAKE) test-request-validation-integration


.PHONY: check-request-validation
check-request-validation: ## Полная проверка C-03
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-config
	$(MAKE) test-request-validation
	$(MAKE) test-grpc
	$(MAKE) test-ai-contract

# ============================================================
# Error Mapping
# ============================================================

.PHONY: test-domain-errors
test-domain-errors: ## Проверить прикладные исключения
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_errors.py \
		-v


.PHONY: test-error-mapping
test-error-mapping: ## Проверить Domain to gRPC Error Mapping
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/presentation/grpc/test_error_mapping.py \
		-v


.PHONY: test-error-interceptor
test-error-interceptor: ## Проверить Error Mapping Interceptor
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/presentation/grpc/test_error_interceptor.py \
		-v


.PHONY: test-error-mapping-integration
test-error-mapping-integration: ## Проверить ошибки через реальный gRPC
	$(TEST_ENV) $(POETRY) run pytest \
		tests/integration/test_grpc_error_mapping.py \
		-v


.PHONY: test-errors
test-errors: ## Все тесты прикладных ошибок
	$(MAKE) test-domain-errors
	$(MAKE) test-error-mapping
	$(MAKE) test-error-interceptor
	$(MAKE) test-error-mapping-integration


.PHONY: check-error-mapping
check-error-mapping: ## Полная проверка C-04
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-errors
	$(MAKE) test-grpc
	$(MAKE) test-request-validation
	$(MAKE) test-ai-contract


# ============================================================
# Application Ports and gRPC Handlers
# ============================================================

.PHONY: test-research-response
test-research-response: ## Проверить Application Response DTO
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/application/schemas/test_research_response.py \
		-v


.PHONY: test-research-response-mapper
test-research-response-mapper: ## Проверить Protobuf Response Mapper
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/presentation/grpc/test_research_response_mapper.py \
		-v


.PHONY: test-grpc-handlers-integration
test-grpc-handlers-integration: ## Проверить gRPC Handlers с Use Cases
	$(TEST_ENV) $(POETRY) run pytest \
		tests/integration/test_grpc_research_handlers.py \
		-v


.PHONY: test-grpc-handlers
test-grpc-handlers: ## Все тесты Application Ports и Handlers
	$(MAKE) test-research-response
	$(MAKE) test-research-response-mapper
	$(MAKE) test-grpc-handlers-integration


.PHONY: check-grpc-handlers
check-grpc-handlers: ## Полная проверка C-05
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-grpc-handlers
	$(MAKE) test-grpc
	$(MAKE) test-ai-contract
	$(MAKE) test-architecture


# ============================================================
# Security and Contract Tests
# ============================================================

.PHONY: test-ai-contract-compatibility
test-ai-contract-compatibility: ## Проверить совместимость protobuf
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/contracts/test_ai_contract_compatibility.py \
		-v


.PHONY: test-grpc-security
test-grpc-security: ## Проверить безопасность gRPC API
	$(TEST_ENV) $(POETRY) run pytest \
		tests/integration/test_grpc_security.py \
		-v


.PHONY: test-security
test-security: ## Проверить безопасность текущего API Layer
	$(MAKE) test-grpc-security
	$(MAKE) test-request-context
	$(MAKE) test-errors
	$(MAKE) test-request-validation
	$(MAKE) test-logging


.PHONY: check-grpc-security
check-grpc-security: ## Проверить Security и Contract Tests
	$(MAKE) contracts-check
	$(MAKE) contracts-regenerate
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-ai-contract
	$(MAKE) test-grpc-security
	$(MAKE) test-architecture


.PHONY: check-stage-c
check-stage-c: ## Локальный Quality Gate транспортного этапа C
	$(MAKE) verify
	$(MAKE) test-ai-contract
	$(MAKE) test-grpc
	$(MAKE) test-architecture


# ============================================================
# Research Domain
# ============================================================
.PHONY: test-research-models
test-research-models: ## Проверить доменные модели Research
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_models.py \
		-v


.PHONY: test-research-policies
test-research-policies: ## Проверить Lifecycle и Budget policies
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_policies.py \
		-v


.PHONY: test-research-domain
test-research-domain: ## Все тесты Research Domain
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/ \
		-v


.PHONY: check-research-domain
check-research-domain: ## Полная проверка D-01
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-research-domain
	$(MAKE) test-research-dto
	$(MAKE) test-research-response
	$(MAKE) test-architecture


# ============================================================
# Research Registry Migration
# ============================================================

.PHONY: test-research-run-model
test-research-run-model: ## Проверить ORM Model ResearchRun
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/infrastructure/postgres/test_research_run_model.py \
		-v


.PHONY: test-research-migration
test-research-migration: test-infrastructure-up ## Проверить миграции Research Registry
	$(TEST_ENV) RUN_RESEARCH_MIGRATION_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_research_runs_migration.py \
		-v


.PHONY: check-research-migration
check-research-migration: ## Полная проверка D-02
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-research-domain
	$(MAKE) test-research-run-model
	$(MAKE) test-research-migration


# ============================================================
# Capacity Registry
# ============================================================

.PHONY: test-capacity-unit
test-capacity-unit: ## Проверить доменные Capacity Policies
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_capacity.py \
		-v


.PHONY: test-capacity-integration
test-capacity-integration: test-infrastructure-up ## Проверить PostgreSQL Capacity Registry
	$(TEST_ENV) RUN_CAPACITY_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_capacity.py \
		-v


.PHONY: test-capacity
test-capacity: ## Все Capacity Tests
	$(MAKE) test-capacity-unit
	$(MAKE) test-capacity-integration


.PHONY: check-capacity
check-capacity: ## Полная проверка D-03
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-capacity
	$(MAKE) test-research-domain
	$(MAKE) test-research-migration
	$(MAKE) test-architecture


# ============================================================
# Research Artifacts
# ============================================================

.PHONY: test-research-events
test-research-events: ## Проверить доменные Research Events
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_events.py \
		-v


.PHONY: test-research-metrics
test-research-metrics: ## Проверить доменные Research Metrics
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_metrics.py \
		-v


.PHONY: test-research-artifacts-unit
test-research-artifacts-unit: ## Проверить доменные модели D-04
	$(MAKE) test-research-events
	$(MAKE) test-research-metrics


.PHONY: test-research-artifacts-integration
test-research-artifacts-integration: test-infrastructure-up ## Проверить PostgreSQL Research Artifacts
	$(TEST_ENV) RUN_RESEARCH_ARTIFACT_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_research_artifacts.py \
		-v


.PHONY: test-research-artifacts
test-research-artifacts: ## Запустить все тесты D-04
	$(MAKE) test-research-artifacts-unit
	$(MAKE) test-research-artifacts-integration


.PHONY: check-research-artifacts
check-research-artifacts: ## Полная проверка D-04
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-research-artifacts
	$(MAKE) test-research-domain
	$(MAKE) test-research-migration
	$(MAKE) test-capacity-integration
	$(MAKE) test-architecture


# ============================================================
# Research Repository and Unit of Work
# ============================================================

.PHONY: test-research-repository
test-research-repository: test-infrastructure-up ## Проверить Research Repository и Unit of Work
	$(TEST_ENV) RUN_RESEARCH_REPOSITORY_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_research_repository.py \
		-v


.PHONY: check-research-repository
check-research-repository: ## Полная проверка D-05
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-research-repository
	$(MAKE) test-research-domain
	$(MAKE) test-research-artifacts
	$(MAKE) test-capacity
	$(MAKE) test-architecture


# ============================================================
# Durable StartResearch — D-06
# ============================================================

.PHONY: test-start-research-unit
test-start-research-unit: ## Проверить StartResearch Application Service
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/application/use_cases/test_start_research.py \
		-v


.PHONY: test-start-research-integration
test-start-research-integration: test-infrastructure-up ## Проверить Durable StartResearch
	$(TEST_ENV) RUN_START_RESEARCH_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_start_research.py \
		-v


.PHONY: test-start-research
test-start-research: ## Все тесты StartResearch
	$(MAKE) test-start-research-unit
	$(MAKE) test-start-research-integration


.PHONY: check-start-research
check-start-research: ## Полная проверка D-06
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-start-research
	$(MAKE) test-research-repository
	$(MAKE) test-research-artifacts
	$(MAKE) test-capacity
	$(MAKE) test-architecture


# ============================================================
# Admission Control
# ============================================================

.PHONY: test-admission-policy
test-admission-policy: ## Проверить доменную Admission Policy
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/tenant/test_admission_policy.py \
		-v


.PHONY: test-admission-control
test-admission-control: ## Проверить Admission Control Service
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/application/services/test_admission_control.py \
		-v


.PHONY: test-admission-migration
test-admission-migration: test-infrastructure-up ## Проверить миграцию tenant admission
	$(TEST_ENV) RUN_ADMISSION_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_admission_migration.py \
		-v


.PHONY: test-admission-unit
test-admission-unit: ## Все Admission Unit Tests
	$(MAKE) test-admission-policy
	$(MAKE) test-admission-control


.PHONY: test-admission
test-admission: ## Все Admission Tests
	$(MAKE) test-admission-unit
	$(MAKE) test-admission-migration
	$(MAKE) test-start-research
	$(MAKE) test-research-repository


.PHONY: check-admission
check-admission: ## Полная проверка D-07
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-admission
	$(MAKE) test-capacity
	$(MAKE) test-research-artifacts
	$(MAKE) test-architecture


# ============================================================
# Architecture v3.0 Adaptation
# ============================================================

.PHONY: test-architecture-v3
test-architecture-v3: ## Проверить границы Control Plane v3.0
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/architecture/test_import_boundaries.py \
		tests/unit/architecture/test_adr_documents.py \
		-v


.PHONY: test-api-runtime
test-api-runtime: ## Проверить lifecycle API
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/test_main_api.py \
		-v


.PHONY: check-architecture-v3
check-architecture-v3: ## Полная проверка V3-01
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-architecture
	$(MAKE) test-api-runtime


# ============================================================
# Scheduling Domain Models
# ============================================================

.PHONY: test-scheduling-policy
test-scheduling-policy: ## Проверить cost-based scheduling
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/tenant/test_scheduling.py \
		-v


.PHONY: test-worker-lease
test-worker-lease: ## Проверить Worker Lease и Fencing
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_lease.py \
		-v


.PHONY: test-scheduling-domain
test-scheduling-domain: ## Все тесты Scheduling Domain
	$(MAKE) test-scheduling-policy
	$(MAKE) test-worker-lease


.PHONY: check-scheduling-domain
check-scheduling-domain: ## Полная проверка V3-02
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-scheduling-domain
	$(MAKE) test-research-domain
	$(MAKE) test-capacity-unit
	$(MAKE) test-admission-unit
	$(MAKE) test-architecture


# ============================================================
# Shard Capacity Domain Models
# ============================================================

.PHONY: test-shard-capacity
test-shard-capacity: ## Проверить доменную модель sharded capacity
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/tenant/test_shard_capacity.py \
		-v


.PHONY: check-shard-capacity
check-shard-capacity: ## Полная проверка V3-03
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-shard-capacity
	$(MAKE) test-capacity-unit
	$(MAKE) test-admission-unit
	$(MAKE) test-scheduling-domain
	$(MAKE) test-architecture


# ============================================================
# Sharded Capacity Migration
# ============================================================

.PHONY: test-shard-capacity-migration
test-shard-capacity-migration: test-infrastructure-up ## Проверить миграцию capacity shards
	$(TEST_ENV) RUN_SHARD_CAPACITY_MIGRATION_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_shard_capacity_migration.py \
		-v


.PHONY: check-shard-capacity-migration
check-shard-capacity-migration: ## Проверить V3-04
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-shard-capacity
	$(MAKE) test-capacity-unit
	$(MAKE) test-admission-unit
	$(MAKE) test-scheduling-domain
	$(MAKE) test-shard-capacity-migration
	$(MAKE) test-architecture


# ============================================================
# Sharded Capacity Repository
# ============================================================

.PHONY: test-shard-capacity-repository
test-shard-capacity-repository: test-infrastructure-up ## Проверить sharded repository
	$(TEST_ENV) RUN_SHARD_CAPACITY_REPOSITORY_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_shard_capacity_repository.py \
		-v


.PHONY: test-capacity-cutover-migration
test-capacity-cutover-migration: test-infrastructure-up ## Проверить capacity cutover
	$(TEST_ENV) RUN_SHARD_CAPACITY_REPOSITORY_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_capacity_cutover_migration.py \
		-v


.PHONY: check-shard-capacity-repository
check-shard-capacity-repository: ## Полная проверка V3-05
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-capacity-unit
	$(MAKE) test-shard-capacity
	$(MAKE) test-admission-unit
	$(MAKE) test-shard-capacity-migration
	$(MAKE) test-capacity-cutover-migration
	$(MAKE) test-shard-capacity-repository
	$(MAKE) test-architecture

# ============================================================
# Admission and StartResearch Regression
# ============================================================

.PHONY: test-admission-regression
test-admission-regression: ## Проверить admission после capacity cutover
	$(MAKE) test-capacity-unit
	$(MAKE) test-shard-capacity
	$(MAKE) test-admission-unit
	$(MAKE) test-capacity-integration
	$(MAKE) test-research-repository
	$(MAKE) test-start-research
	$(MAKE) test-admission


.PHONY: test-capacity-migration-regression
test-capacity-migration-regression: ## Проверить историю capacity migrations
	$(MAKE) test-shard-capacity-migration
	$(MAKE) test-capacity-cutover-migration


.PHONY: check-admission-regression
check-admission-regression: ## Полная проверка V3-06
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-scheduling-domain
	$(MAKE) test-shard-capacity-repository
	$(MAKE) test-capacity-migration-regression
	$(MAKE) test-admission-regression
	$(MAKE) test-architecture


# ============================================================
# Capacity Rebalancer
# ============================================================

.PHONY: test-capacity-rebalancer-unit
test-capacity-rebalancer-unit: ## Проверить Capacity Rebalancer Unit Tests
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/tenant/test_capacity_rebalancer_policy.py \
		tests/unit/application/services/test_capacity_rebalancer_service.py \
		-v


.PHONY: test-capacity-rebalancer-integration
test-capacity-rebalancer-integration: test-infrastructure-up ## Проверить PostgreSQL Rebalancer
	$(TEST_ENV) RUN_CAPACITY_REBALANCER_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_capacity_rebalancer_repository.py \
		-v


.PHONY: test-capacity-rebalancer
test-capacity-rebalancer: ## Все проверки Capacity Rebalancer
	$(MAKE) test-capacity-rebalancer-unit
	$(MAKE) test-capacity-rebalancer-integration


.PHONY: check-capacity-rebalancer
check-capacity-rebalancer: ## Проверить V3-07
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-capacity-unit
	$(MAKE) test-shard-capacity
	$(MAKE) test-capacity-rebalancer
	$(MAKE) test-architecture

# ============================================================
# Worker Lease Table
# ============================================================

.PHONY: test-worker-lease-migration
test-worker-lease-migration: test-infrastructure-up ## Проверить миграцию Worker Lease
	$(TEST_ENV) RUN_WORKER_LEASE_MIGRATION_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_worker_lease_migration.py \
		-v


.PHONY: check-worker-lease-migration
check-worker-lease-migration: ## Проверить V3-08
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-worker-lease
	$(MAKE) test-worker-lease-migration
	$(MAKE) test-architecture

# ============================================================
# Research Repository Adaptation — V3-09
# ============================================================

.PHONY: test-worker-lease-orm
test-worker-lease-orm: ## Проверить ORM-модели ResearchRun и Worker Lease
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/infrastructure/postgres/test_research_run_model.py \
		tests/unit/infrastructure/postgres/test_worker_lease_model.py \
		-v


.PHONY: test-worker-lease-cutover
test-worker-lease-cutover: test-infrastructure-up ## Проверить Worker Lease Cutover
	$(TEST_ENV) RUN_WORKER_LEASE_CUTOVER_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_worker_lease_cutover.py \
		-v


.PHONY: check-worker-lease-repository
check-worker-lease-repository: ## Проверить V3-09
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-worker-lease
	$(MAKE) test-worker-lease-orm
	$(MAKE) test-worker-lease-migration
	$(MAKE) test-worker-lease-cutover
	$(MAKE) test-research-repository
	$(MAKE) test-start-research
	$(MAKE) test-architecture


# ============================================================
# Security Domain
# ============================================================

.PHONY: test-security-domain
test-security-domain: ## Проверить доменные модели безопасности
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/security/ \
		-v


.PHONY: check-security-domain
check-security-domain: ## Проверить V3-10.1
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-security-domain
	$(MAKE) test-architecture

# ============================================================
# Service Authentication
# ============================================================

.PHONY: test-service-authentication-unit
test-service-authentication-unit: ## Проверить аутентификацию микросервисов
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/security/test_service_token.py \
		tests/unit/security/test_trusted_keys.py \
		tests/unit/presentation/grpc/test_service_credentials.py \
		-v


.PHONY: check-service-authentication
check-service-authentication: ## Проверить Service Authentication
	$(MAKE) lock-check
	$(MAKE) check-runtime-dev
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-security-domain
	$(MAKE) test-service-authentication-unit
	$(MAKE) test-grpc-security
	$(MAKE) test-architecture

# ============================================================
# PostgreSQL Security Roles
# ============================================================

.PHONY: test-postgres-security-roles
test-postgres-security-roles: test-infrastructure-up ## Проверить роли безопасности PostgreSQL
	$(TEST_ENV) RUN_POSTGRES_SECURITY_ROLE_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_postgres_security_roles.py \
		-v


.PHONY: check-postgres-security-roles
check-postgres-security-roles: ## Проверить V3-10.3.1
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-postgres-security-roles
	$(MAKE) test-architecture


# ============================================================
# PostgreSQL Registry RLS — V3-10.3.2
# ============================================================

.PHONY: test-postgres-registry-rls
test-postgres-registry-rls: test-infrastructure-up ## Проверить Registry RLS
	$(TEST_ENV) RUN_POSTGRES_REGISTRY_RLS_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_alembic_transaction_regression.py \
		tests/integration/test_postgres_registry_rls.py \
		-v


.PHONY: check-postgres-registry-rls
check-postgres-registry-rls: ## Проверить V3-10.3.2
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-postgres-security-roles
	$(MAKE) test-postgres-registry-rls
	$(MAKE) test-architecture

# ============================================================
# PostgreSQL Child Tables RLS
# ============================================================

.PHONY: test-postgres-child-rls
test-postgres-child-rls: test-infrastructure-up ## Проверить RLS дочерних таблиц
	$(TEST_ENV) RUN_POSTGRES_CHILD_RLS_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_postgres_child_rls.py \
		-v


.PHONY: check-postgres-child-rls
check-postgres-child-rls: ## Проверить V3-10.3.3
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-postgres-security-roles
	$(MAKE) test-postgres-registry-rls
	$(MAKE) test-postgres-child-rls
	$(MAKE) test-architecture

# ============================================================
# Transaction Security Context — V3-10.4.1
# ============================================================

.PHONY: test-database-security-context-unit
test-database-security-context-unit: ## Проверить контекст безопасности PostgreSQL
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/infrastructure/postgres/test_database_security_context.py \
		-v


.PHONY: test-postgres-transaction-security
test-postgres-transaction-security: test-infrastructure-up ## Проверить транзакционную изоляцию PostgreSQL
	$(TEST_ENV) RUN_POSTGRES_TRANSACTION_SECURITY_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_postgres_transaction_security.py \
		-v


.PHONY: check-postgres-transaction-security
check-postgres-transaction-security: ## Проверить V3-10.4.1
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-security-domain
	$(MAKE) test-database-security-context-unit
	$(MAKE) test-postgres-transaction-security
	$(MAKE) test-architecture


# ============================================================
# Secure Unit of Work
# ============================================================

.PHONY: test-secure-unit-of-work
test-secure-unit-of-work: ## Проверить защищённый Unit of Work
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/infrastructure/postgres/test_secure_unit_of_work.py \
		-v


.PHONY: check-secure-unit-of-work
check-secure-unit-of-work: ## Проверить V3-10.4.2
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-security-domain
	$(MAKE) test-database-security-context-unit
	$(MAKE) test-secure-unit-of-work
	$(MAKE) test-postgres-transaction-security
	$(MAKE) test-research-repository
	$(MAKE) test-start-research
	$(MAKE) test-architecture

# ============================================================
# PostgreSQL Runtime Pools
# ============================================================

.PHONY: test-postgres-runtime-unit
test-postgres-runtime-unit: ## Проверить настройки и runtime-пулы
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/core/test_postgres_runtime_settings.py \
		tests/unit/infrastructure/postgres/test_postgres_runtime_pool_unit.py \
		-v


.PHONY: test-postgres-runtime-pool
test-postgres-runtime-pool: test-infrastructure-up ## Проверить настоящие PostgreSQL runtime credentials
	$(TEST_ENV) RUN_POSTGRES_RUNTIME_POOL_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_postgres_runtime_pool.py \
		-v


.PHONY: check-postgres-runtime-pool
check-postgres-runtime-pool: ## Проверить V3-10.4.3
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-postgres-runtime-unit
	$(MAKE) test-postgres-runtime-pool
	$(MAKE) test-postgres-security-roles
	$(MAKE) test-postgres-transaction-security
	$(MAKE) test-secure-unit-of-work
	$(MAKE) test-architecture


# ============================================================
# Research Idempotency Security
# ============================================================

.PHONY: test-idempotency-error-mapping
test-idempotency-error-mapping: ## Проверить обработку конфликтов идемпотентности
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/infrastructure/postgres/test_idempotency_error_mapping.py \
		-v


.PHONY: check-research-idempotency
check-research-idempotency: ## Проверить безопасность идемпотентности
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-idempotency-error-mapping
	$(MAKE) test-start-research-unit
	$(MAKE) test-start-research-integration
	$(MAKE) test-postgres-runtime-pool
	$(MAKE) test-architecture


# ============================================================
# Security Foundation
# ============================================================

.PHONY: test-security-foundation-unit
test-security-foundation-unit: ## Проверить Security Foundation
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/security/ \
		tests/unit/security/ \
		tests/unit/application/use_cases/test_secure_start_research.py \
		tests/unit/infrastructure/postgres/test_database_security_context.py \
		tests/unit/infrastructure/postgres/test_secure_unit_of_work.py \
		tests/unit/infrastructure/postgres/test_postgres_runtime_pool_unit.py \
		tests/unit/infrastructure/postgres/test_idempotency_error_mapping.py \
		tests/unit/core/test_postgres_runtime_settings.py \
		-v


.PHONY: check-security-foundation
check-security-foundation: ## Проверить весь блок V3-10
	$(MAKE) lock-check
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-security-foundation-unit
	$(MAKE) test-grpc-security
	$(MAKE) test-postgres-security-roles
	$(MAKE) test-postgres-registry-rls
	$(MAKE) test-postgres-child-rls
	$(MAKE) test-postgres-transaction-security
	$(MAKE) test-postgres-runtime-pool
	$(MAKE) test-research-repository
	$(MAKE) test-start-research-unit
	$(MAKE) test-start-research-integration
	$(MAKE) test-architecture


# ============================================================
# PostgreSQL Fair-share Scheduler
# ============================================================

.PHONY: test-scheduler
test-scheduler: test-infrastructure-up ## Проверить PostgreSQL Fair-share Scheduler
	$(TEST_ENV) RUN_POSTGRES_SCHEDULER_TESTS=1 \
		$(POETRY) run pytest \
		tests/unit/domain/research/test_fair_share_scheduling.py \
		tests/integration/test_scheduler_repository.py \
		-v

.PHONY: check-scheduler
check-scheduler: ## Проверить E-02
	$(MAKE) verify-fast
	$(MAKE) test-scheduler
	$(MAKE) check-security-foundation

# ============================================================
# Transactional Batch Claim
# ============================================================

.PHONY: test-claim-unit
test-claim-unit: ## Проверить прикладной Claim
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/application/use_cases/test_claim_research.py \
		tests/unit/infrastructure/postgres/test_execution_context_mapper.py \
		tests/unit/core/test_postgres_runtime_settings.py \
		-v


.PHONY: test-claim-integration
test-claim-integration: test-infrastructure-up ## Проверить Transactional Claim
	$(TEST_ENV) RUN_POSTGRES_CLAIM_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_transactional_claim.py \
		-v


.PHONY: test-claim
test-claim: ## Проверить весь Transactional Batch Claim
	$(MAKE) test-claim-unit
	$(MAKE) test-claim-integration


.PHONY: check-claim
check-claim: ## Quality Gate E-03
	$(MAKE) verify-fast
	$(MAKE) test-claim
	$(MAKE) test-scheduler
	$(MAKE) check-security-foundation

# ============================================================
# HeartbeatBatch
# ============================================================

.PHONY: test-heartbeat-unit
test-heartbeat-unit: ## Проверить прикладной HeartbeatBatch
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_heartbeat_policy.py \
		tests/unit/application/schemas/test_heartbeat.py \
		tests/unit/application/use_cases/test_heartbeat_batch.py \
		-v


.PHONY: test-heartbeat-integration
test-heartbeat-integration: test-infrastructure-up ## Проверить PostgreSQL Heartbeat
	$(TEST_ENV) RUN_POSTGRES_HEARTBEAT_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_transactional_heartbeat.py \
		-v


.PHONY: test-heartbeat
test-heartbeat: ## Проверить весь HeartbeatBatch
	$(MAKE) test-heartbeat-unit
	$(MAKE) test-heartbeat-integration


.PHONY: check-heartbeat
check-heartbeat: ## Quality Gate E-04
	$(MAKE) verify-fast
	$(MAKE) test-heartbeat
	$(MAKE) test-claim

# ============================================================
# Reclaim expired running
# ============================================================

.PHONY: test-reclaim-unit
test-reclaim-unit: ## Проверить Reclaim Domain Policy
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_reclaim_policy.py \
		-v


.PHONY: test-reclaim-integration
test-reclaim-integration: test-infrastructure-up ## Проверить Reclaim
	$(TEST_ENV) RUN_POSTGRES_RECLAIM_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_transactional_reclaim.py \
		-v


.PHONY: test-reclaim
test-reclaim: ## Проверить Reclaim целиком
	$(MAKE) test-reclaim-unit
	$(MAKE) test-reclaim-integration


.PHONY: check-reclaim
check-reclaim: ## Quality Gate E-05
	$(MAKE) verify-fast
	$(MAKE) test-reclaim
	$(MAKE) test-claim
	$(MAKE) test-heartbeat

# ============================================================
# Per-pod concurrency
# ============================================================

.PHONY: test-concurrency
test-concurrency: ## Проверить локальную конкурентность Worker
	$(POETRY) run pytest \
		tests/unit/worker/test_concurrency.py \
		-v


.PHONY: check-concurrency
check-concurrency: ## Quality Gate E-06
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-concurrency

# ============================================================
# Multiprocess Scheduler Tests
# ============================================================

.PHONY: test-scheduler-multiprocess
test-scheduler-multiprocess: test-infrastructure-up ## Проверить многопроцессный Scheduler
	$(TEST_ENV) RUN_POSTGRES_MULTIPROCESS_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_scheduler_claim.py \
		tests/integration/test_scheduler_fairness.py \
		tests/integration/test_scheduler_recovery.py \
		-v

.PHONY: check-scheduler-multiprocess
check-scheduler-multiprocess: ## Quality Gate E-07
	$(MAKE) verify-fast
	$(MAKE) test-scheduler
	$(MAKE) test-claim
	$(MAKE) test-heartbeat
	$(MAKE) test-reclaim
	$(MAKE) test-scheduler-multiprocess

# ============================================================
# Internal Execution API
# ============================================================

.PHONY: test-execution-mappers
test-execution-mappers: ## Проверить мапперы Execution API
	$(POETRY) run pytest \
		tests/unit/presentation/grpc/test_execution_request_mapper.py \
		tests/unit/presentation/grpc/test_execution_response_mapper.py \
		-v


.PHONY: test-execution-contracts
test-execution-contracts: ## Проверить Execution API Contracts
	$(POETRY) run pytest \
		tests/contract/test_ai_execution_contracts.py \
		-v


.PHONY: check-execution-contracts
check-execution-contracts: ## Проверить внутренние контракты
	$(MAKE) contracts-check
	$(MAKE) contracts-regenerate
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck
	$(MAKE) test-execution-mappers
	$(MAKE) test-execution-contracts

# ============================================================
# Execution Authentication
# ============================================================

.PHONY: test-execution-authentication
test-execution-authentication: ## Проверить аутентификацию Worker
	$(POETRY) run pytest \
		tests/unit/presentation/grpc/test_execution_context.py \
		tests/unit/presentation/grpc/test_execution_authentication.py \
		-v


.PHONY: test-execution-servicer
test-execution-servicer: ## Проверить внутренний Execution Servicer
	$(POETRY) run pytest \
		tests/unit/presentation/grpc/test_execution_servicer.py \
		-v


.PHONY: test-execution-grpc
test-execution-grpc: ## Проверить внутренний gRPC транспорт
	$(POETRY) run pytest \
		tests/integration/test_execution_grpc.py \
		-v


.PHONY: check-execution-api
check-execution-api: ## Quality Gate внутреннего Execution API
	$(MAKE) check-execution-contracts
	$(MAKE) test-execution-authentication
	$(MAKE) test-execution-servicer
	$(MAKE) test-execution-grpc


.PHONY: test-execution-grpc-e2e
test-execution-grpc-e2e: test-infrastructure-up ## Проверить Execution API с TLS и PostgreSQL
	$(TEST_ENV) RUN_EXECUTION_GRPC_E2E_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_execution_grpc_e2e.py \
		-v


.PHONY: check-execution-grpc-e2e
check-execution-grpc-e2e: ## Проверить F-01.12.7
	$(MAKE) lint
	$(MAKE) typecheck
	$(MAKE) test-execution-grpc-e2e


.PHONY: test-finalization-domain
test-finalization-domain: ## Проверить доменную модель финализации
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/domain/research/test_finalization_policy.py \
		tests/unit/application/schemas/test_research_finalization.py \
		tests/unit/application/services/test_finalization_request_hash.py \
		-v


.PHONY: test-finalization-queries
test-finalization-queries: ## Проверить SQL-запросы финализации
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/infrastructure/postgres/test_finalization_queries.py \
		-v


.PHONY: test-finalization-unit
test-finalization-unit: ## Проверить компоненты финализации
	$(MAKE) test-finalization-domain
	$(MAKE) test-finalization-queries
	$(MAKE) test-finalization-adapter


.PHONY: test-finalization-adapter
test-finalization-adapter: ## Проверить транзакционный адаптер финализации
	$(TEST_ENV) $(POETRY) run pytest \
		tests/unit/infrastructure/postgres/test_finalization_mapper.py \
		tests/unit/infrastructure/postgres/test_transactional_finalization.py \
		-v


.PHONY: test-finalization-integration
test-finalization-integration: test-infrastructure-up ## Проверить PostgreSQL финализацию
	$(TEST_ENV) RUN_POSTGRES_FINALIZATION_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_transactional_finalization.py \
		-v


.PHONY: test-finalization-security
test-finalization-security: test-infrastructure-up ## Проверить безопасность финализации
	$(TEST_ENV) RUN_POSTGRES_FINALIZATION_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_finalization_security.py \
		-v


.PHONY: test-finalization
test-finalization: ## Проверить весь механизм финализации
	$(MAKE) test-finalization-unit
	$(MAKE) test-finalization-integration
	$(MAKE) test-finalization-security


.PHONY: check-finalization
check-finalization: ## Quality Gate Research Finalization
	$(MAKE) verify-fast
	$(MAKE) test-finalization
	$(MAKE) test-execution-contracts


.PHONY: test-finalization-grpc-e2e
test-finalization-grpc-e2e: test-infrastructure-up ## Run Finalization gRPC E2E tests
	$(TEST_ENV) RUN_FINALIZATION_GRPC_E2E_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_finalization_grpc_e2e.py \
		-v


# ============================================================
# AI Worker Cross-service E2E
# ============================================================

AI_WORKER_PROJECT_PATH ?= $(ROOT_DIR)/../ai_worker

.PHONY: test-worker-finalization-faults
.PHONY: test-worker-recovery-e2e
.PHONY: test-worker-execution-e2e
.PHONY: test-finalization-atomicity

test-worker-finalization-faults: test-infrastructure-up ## Проверить сбои финализации AI Worker
	$(TEST_ENV) \
		RUN_WORKER_EXECUTION_E2E_TESTS=1 \
		AI_WORKER_PROJECT_PATH="$(AI_WORKER_PROJECT_PATH)" \
		$(POETRY) run pytest \
		tests/integration/test_worker_finalization_faults.py \
		-v --tb=short

test-worker-recovery-e2e: test-infrastructure-up ## Проверить восстановление исследований AI Worker
	$(TEST_ENV) \
		RUN_WORKER_EXECUTION_E2E_TESTS=1 \
		AI_WORKER_PROJECT_PATH="$(AI_WORKER_PROJECT_PATH)" \
		$(POETRY) run pytest \
		tests/integration/test_worker_recovery_e2e.py \
		-v --tb=short

test-worker-execution-e2e: test-infrastructure-up ## Проверить Execution Plane AI Worker
	$(TEST_ENV) \
		RUN_WORKER_EXECUTION_E2E_TESTS=1 \
		AI_WORKER_PROJECT_PATH="$(AI_WORKER_PROJECT_PATH)" \
		$(POETRY) run pytest \
		tests/integration/test_worker_execution_e2e.py \
		tests/integration/test_worker_finalization_faults.py \
		tests/integration/test_worker_recovery_e2e.py \
		tests/integration/test_worker_cancellation_e2e.py \
		-v --tb=short

test-finalization-atomicity: test-infrastructure-up ## Проверить атомарность финализации исследований
	$(TEST_ENV) \
		RUN_POSTGRES_FINALIZATION_TESTS=1 \
		$(POETRY) run pytest \
		tests/integration/test_finalization_atomicity.py \
		-v --tb=short

.PHONY: quality-gate-static
quality-gate-static: ## Проверить качество исходного кода
	$(MAKE) lock-check
	$(MAKE) lint
	$(MAKE) format-check
	$(MAKE) typecheck

# ============================================================
# Execution Plane Full Quality Gate
# ============================================================

QUALITY_GATE_REPORT_DIR ?= $(ROOT_DIR)/reports/execution-quality-gate

.PHONY: quality-gate-execution

quality-gate-execution: ## Выполнить Full Execution Plane Quality Gate
	$(POETRY) run python \
		scripts/quality_gate.py \
		--service-root "$(ROOT_DIR)" \
		--worker-root "$(AI_WORKER_PROJECT_PATH)" \
		--report-directory "$(QUALITY_GATE_REPORT_DIR)"

# ============================================================
# Cancellation & Maintenance Security
# ============================================================

.PHONY: test-cancellation-integration
test-cancellation-integration: test-infrastructure-up
	$(TEST_ENV) \
		$(POETRY) run pytest \
		tests/integration/test_transactional_cancellation.py \
		-v --tb=short

.PHONY: test-maintenance-integration
test-maintenance-integration: test-infrastructure-up
	$(TEST_ENV) \
		$(POETRY) run pytest \
		tests/integration/test_transactional_maintenance.py \
		-v --tb=short

.PHONY: test-cancellation-maintenance
test-cancellation-maintenance: test-infrastructure-up ## Проверить Cancellation и Maintenance
	$(TEST_ENV) \
		$(POETRY) run pytest \
		tests/integration/test_transactional_cancellation.py \
		tests/integration/test_transactional_maintenance.py \
		tests/integration/test_maintenance_security.py \
		tests/integration/test_running_maintenance.py \
		tests/integration/test_maintenance_runtime_security.py \
		-v --tb=short

.PHONY: test-maintenance-security
test-maintenance-security: test-infrastructure-up ## Проверить PostgreSQL Security для Maintenance
	$(TEST_ENV) \
		$(POETRY) run pytest \
		tests/integration/test_maintenance_security.py \
		-v --tb=short

.PHONY: test-running-maintenance
test-running-maintenance: test-infrastructure-up ## Проверить Maintenance для RUNNING-исследований
	$(TEST_ENV) \
		$(POETRY) run pytest \
		tests/integration/test_running_maintenance.py \
		-v --tb=short

.PHONY: test-maintenance-runtime-security
test-maintenance-runtime-security: test-infrastructure-up ## Проверить Maintenance Runtime Security
	$(TEST_ENV) \
		$(POETRY) run pytest \
		tests/integration/test_maintenance_runtime_security.py \
		-v --tb=short

.PHONY: test-maintenance-runtime
test-maintenance-runtime: ## Проверить Maintenance Runtime и управление Sweeper Process
	$(TEST_ENV) \
		$(POETRY) run pytest \
		tests/unit/maintenance/test_runtime.py \
		tests/unit/helpers/test_sweeper_subprocess.py \
		-v --tb=short

.PHONY: test-worker-cancellation-e2e
test-worker-cancellation-e2e: test-infrastructure-up ## Проверить сквозную отмену исследований
	$(TEST_ENV) \
		RUN_WORKER_EXECUTION_E2E_TESTS=1 \
		AI_WORKER_PROJECT_PATH="$(AI_WORKER_PROJECT_PATH)" \
		$(POETRY) run pytest \
		tests/integration/test_worker_cancellation_e2e.py \
		-v --tb=short

.PHONY: check-analytics-contracts
check-analytics-contracts: ## Проверить согласованность Analytics protobuf-контрактов
	$(POETRY) run python \
		scripts/check_analytics_contracts.py \
		--ai-service-root "$(ROOT_DIR)" \
		--ai-worker-root "$(AI_WORKER_PROJECT_PATH)" \
		--analytics-service-root "$(ANALYTICS_SERVICE_PROJECT_PATH)"


.PHONY: test-analytics-contract-checker
test-analytics-contract-checker: ## Проверить механизм сравнения Analytics-контрактов
	$(TEST_ENV) \
		$(POETRY) run pytest \
		tests/unit/scripts/test_check_analytics_contracts.py \
		-v --tb=short
