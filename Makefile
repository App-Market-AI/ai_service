.DEFAULT_GOAL := help

SHELL := /bin/bash
ROOT_DIR := $(CURDIR)
POETRY := poetry
PYTHONPATH := $(ROOT_DIR):$(ROOT_DIR)/src/generated

PROJECT_NAME := appmarket-ai
NETWORK_NAME := appmarket-network
SERVICE := ai-service

# Alembic
ALEMBIC := $(POETRY) run alembic
REVISION ?= head
MESSAGE ?=

# Postgres
POSTGRES_SERVICE := ai-postgres

# Docker
ENV_FILE := $(ROOT_DIR)/.env
COMPOSE_FILE := $(ROOT_DIR)/docker/app/docker-compose.yml
INFRA_SERVICES := ai-postgres ai-redis
COMPOSE := docker compose \
	--project-name $(PROJECT_NAME) \
	--env-file "$(ENV_FILE)" \
	-f "$(COMPOSE_FILE)"

# Protobuf
CONTRACTS_DIR := $(ROOT_DIR)/contracts/shared
CONTRACTS_VERSION ?=
GENERATED_DIR := $(ROOT_DIR)/src/generated

# gRPC
GRPC_ADDRESS := localhost:40003
GRPC_CLI := $(POETRY) run python -m src.cli.grpc

# Architecture Capacity
CAPACITY_RESEARCH_RPS ?= 1
CAPACITY_EXECUTION_SECONDS ?= 19
CAPACITY_WORKER_CONCURRENCY ?= 50
CAPACITY_WORKER_UTILIZATION ?= 0.7

# Infrastucture Docker
INFRA_TEST_COMPOSE_FILE := $(ROOT_DIR)/docker/test/docker-compose.infrastructure.yml

INFRA_TEST_COMPOSE := docker compose \
	--project-name appmarket-ai-test \
	-f "$(INFRA_TEST_COMPOSE_FILE)"

.PHONY: \
	help install lock lock-check run \
	migration-create migration-up migration-down migration-current migration-history migration-check \
	postgres-up postgres-down postgres-logs postgres-ping postgres-shell postgres-tables postgres-test-init postgres-test-migrate \
	network pull images build rebuild up down restart update stop start clean ps logs logs-all shell config infra-up infra-down \
	test lint format check \
	grpc-health grpc-services grpc-info grpc-dependencies grpc-describe \
	contracts-init contracts-install contracts-update contracts-version contracts-check contracts-build contracts-generate contracts-clean contracts-info \
	capacity-model test-capacity-model test-adr test-failure-model test-architecture test-definition-of-done check-stage-a \
	runtime-info install-dev install-production check-lock check-runtime check-runtime-dev test-runtime audit-dependencies check-runtime-all check-config test-config \
	test-logging check-logging \
	test-infrastructure-unit test-infrastructure-up test-infrastructure-down test-infrastructure-logs test-infrastructure-integration test-infrastructure \
	test-grpc-unit test-grpc-integration test-grpc grpc-liveness grpc-readiness


# ======================== Основные
help: ## Показать список доступных команд
	@echo ""
	@echo "AppMarketAI — AI Service"
	@echo "=========================================="
	@echo ""
	@awk 'BEGIN {FS = ":.*## "} \
	/^[a-zA-Z_-]+:.*## / { \
		printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2 \
	}' $(MAKEFILE_LIST)
	@echo ""

install: ## Установить зависимости проекта
	$(POETRY) install --no-root

lock: ## Создать или обновить poetry.lock
	$(POETRY) lock

lock-check: ## Проверить актуальность poetry.lock
	$(POETRY) check --lock

run: ## Запустить приложение локально
	PYTHONPATH="$(PYTHONPATH)" $(POETRY) run python -m src.main_api


# ======================== Alembic
migration-create: postgres-up ## Создать миграцию
	$(ALEMBIC) revision --autogenerate -m "$(MESSAGE)"
migration-up: postgres-up ## Применить миграции
	$(ALEMBIC) upgrade "$(REVISION)"
migration-down: postgres-up ## Откатить последнюю миграцию
	$(ALEMBIC) downgrade -1
migration-current: postgres-up ## Текущая миграция
	$(ALEMBIC) current
migration-history: ## История миграций
	$(ALEMBIC) history
migration-check: postgres-up ## Проверить изменения моделей
	$(ALEMBIC) check

# ======================== Postgres
# Postgres
postgres-up: network ## Запустить PostgreSQL
	$(COMPOSE) up -d --wait $(POSTGRES_SERVICE)
postgres-down: ## Остановить PostgreSQL
	$(COMPOSE) stop $(POSTGRES_SERVICE)
postgres-logs: ## Логи PostgreSQL
	$(COMPOSE) logs -f $(POSTGRES_SERVICE)
postgres-ping: ## Проверить PostgreSQL
	$(COMPOSE) exec -T $(POSTGRES_SERVICE) \
		sh -c 'pg_isready -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'
postgres-shell: ## Открыть PostgreSQL Shell
	$(COMPOSE) exec $(POSTGRES_SERVICE) \
		sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'
postgres-tables: ## Список таблиц
	$(COMPOSE) exec -T $(POSTGRES_SERVICE) \
		sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "\dt"'
postgres-test-init: postgres-up ## Создать тестовую БД
	$(COMPOSE) exec -T $(POSTGRES_SERVICE) \
		sh -ec 'psql -U "$$POSTGRES_USER" -d postgres -tAc \
		"SELECT 1 FROM pg_database WHERE datname = '\''ai_test'\''" \
		| grep -qx 1 || createdb -U "$$POSTGRES_USER" ai_test'
postgres-test-migrate: postgres-test-init ## Применить миграции тестовой БД
	POSTGRES_DB=ai_test $(ALEMBIC) upgrade head

# ======================== Docker
network: ## Создать Docker-сеть при ее отсутствии
	@docker network inspect $(NETWORK_NAME) >/dev/null 2>&1 || \
		docker network create $(NETWORK_NAME)

pull: ## Скачать образы инфраструктуры
	$(COMPOSE) --parallel 1 pull --policy missing $(INFRA_SERVICES)

images: ## Показать Docker-образы проекта
	$(COMPOSE) images

build: lock-check ## Собрать Docker-образ приложения
	$(COMPOSE) build $(SERVICE)

rebuild: lock-check ## Пересобрать Docker-образ без кеша
	$(COMPOSE) build --no-cache $(SERVICE)

up: network lock-check ## Собрать и запустить все контейнеры
	$(COMPOSE) --parallel 1 pull --policy missing $(INFRA_SERVICES)
	$(COMPOSE) build $(SERVICE)
	$(COMPOSE) up -d --no-build --pull never

down: ## Остановить и удалить контейнеры
	$(COMPOSE) down

restart: ## Перезапустить приложение
	$(COMPOSE) restart $(SERVICE)

update: ## Пересобрать и обновить приложение
	$(COMPOSE) up -d --build --no-deps $(SERVICE)

stop: ## Остановить все контейнеры
	$(COMPOSE) stop

start: network ## Запустить существующие контейнеры
	$(COMPOSE) start

clean: ## Удалить контейнеры и volumes Analytics (БД/ClickHouse/Redis/Qdrant будут стёрты)
	@read -p "Удалить все volumes проекта? [y/N] " ans; [ "$$ans" = "y" ] || exit 1
	$(COMPOSE) down -v

ps: ## Показать состояние контейнеров
	$(COMPOSE) ps

logs: ## Показать логи приложения
	$(COMPOSE) logs -f --tail=100 $(SERVICE)

logs-all: ## Показать логи всех контейнеров
	$(COMPOSE) logs -f --tail=100

shell: ## Открыть терминал внутри приложения
	$(COMPOSE) exec $(SERVICE) /bin/bash

config: ## Проверить конфигурацию Docker Compose
	$(COMPOSE) config --quiet

infra-up: network ## Запустить только инфраструктуру
	$(COMPOSE) up -d --wait $(INFRA_SERVICES)

infra-down: ## Остановить инфраструктуру
	$(COMPOSE) stop $(INFRA_SERVICES)

# ======================== Test
test: ## Запустить тесты
	$(POETRY) run pytest -v

lint: ## Проверить код с помощью Ruff
	$(POETRY) run ruff check src tests

format: ## Отформатировать код
	$(POETRY) run ruff format src tests

check: lint ## Проверить линтер и форматирование
	$(POETRY) run ruff format --check src tests


# ======================== gRPC
# gRPC
grpc-health: ## Проверить доступность gRPC Server
	$(GRPC_CLI) health --address "$(GRPC_ADDRESS)"

grpc-services: ## Показать список доступных gRPC-сервисов
	$(GRPC_CLI) services --address "$(GRPC_ADDRESS)"

grpc-info: ## Получить информацию об Analytics Service
	$(GRPC_CLI) info --address "$(GRPC_ADDRESS)"

grpc-dependencies: ## Проверить подключения к инфраструктуре
	$(GRPC_CLI) dependencies --address "$(GRPC_ADDRESS)"

grpc-describe: ## Показать описание локального SystemService
	$(GRPC_CLI) describe

test-grpc-unit: ## Unit-тесты gRPC
	$(POETRY) run pytest \
		tests/unit/presentation/grpc/ \
		-v

test-grpc-integration: ## Интеграционные тесты gRPC
	$(POETRY) run pytest \
		tests/integration/test_grpc_server.py \
		tests/integration/test_grpc_interceptor.py \
		-v

test-grpc: test-grpc-unit test-grpc-integration ## Все gRPC тесты

grpc-liveness: ## Проверка liveness AI Service
	$(POETRY) run python -m src.healthcheck \
		--service liveness

grpc-readiness: ## Проверка readiness AI Service
	$(POETRY) run python -m src.healthcheck \
		--service readiness
# ======================== Protobuf
contracts-init: ## Initialize contracts submodule
	git submodule update --init --recursive -- contracts/shared

contracts-install: contracts-init ## Install contract dependencies
	$(POETRY) install --with dev --no-root
	@PYTHON_EXECUTABLE="$$($(POETRY) env info --executable)" && \
		test -x "$$PYTHON_EXECUTABLE" && \
		$(MAKE) -C "$(CONTRACTS_DIR)" install-python \
			PYTHON_RUN="\"$$PYTHON_EXECUTABLE\""

contracts-update: contracts-init ## Update contracts version
	@test -n "$(CONTRACTS_VERSION)" || \
		(echo "Specify CONTRACTS_VERSION"; exit 1)
	git -C "$(CONTRACTS_DIR)" fetch --tags
	git -C "$(CONTRACTS_DIR)" checkout --detach "$(CONTRACTS_VERSION)"

contracts-version: ## Show contracts version
	git -C "$(CONTRACTS_DIR)" describe --tags --always
	git -C "$(CONTRACTS_DIR)" rev-parse HEAD

contracts-check: ## Validate protobuf contracts
	$(MAKE) -C "$(CONTRACTS_DIR)" check

contracts-build: ## Build protobuf descriptor set
	$(MAKE) -C "$(CONTRACTS_DIR)" build

contracts-generate: ## Generate Python protobuf and gRPC bindings
	@PYTHON_EXECUTABLE="$$($(POETRY) env info --executable)" && \
		test -x "$$PYTHON_EXECUTABLE" && \
		$(MAKE) -C "$(CONTRACTS_DIR)" generate-python \
			PYTHON_RUN="\"$$PYTHON_EXECUTABLE\"" \
			PYTHON_OUT="$(GENERATED_DIR)"
	@find "$(GENERATED_DIR)" -type d \
		-not -name '__pycache__' \
		-exec touch '{}/__init__.py' \;
	@echo "Contracts generated successfully"

contracts-clean: ## Remove generated contracts
	rm -rf "$(GENERATED_DIR)"

contracts-info: ## Show contracts configuration
	@echo "ROOT_DIR:          $(ROOT_DIR)"
	@echo "CONTRACTS_DIR:     $(CONTRACTS_DIR)"
	@echo "CONTRACTS_VERSION: $(CONTRACTS_VERSION)"
	@echo "GENERATED_DIR:     $(GENERATED_DIR)"
	@echo "PYTHON:            $$($(POETRY) env info --executable)"

# ======================== Architecture Capacity
capacity-model: ## Расчёт ёмкости AI Service
	$(POETRY) run python scripts/capacity_model.py \
		--research-rps "$(CAPACITY_RESEARCH_RPS)" \
		--execution-seconds "$(CAPACITY_EXECUTION_SECONDS)" \
		--worker-concurrency "$(CAPACITY_WORKER_CONCURRENCY)" \
		--worker-utilization "$(CAPACITY_WORKER_UTILIZATION)"


test-capacity-model: ## Проверка расчётов Capacity Model
	$(POETRY) run pytest \
		tests/unit/architecture/test_capacity_model.py \
		-v


# ======================== Architecture Decision Records
test-adr: ## Проверка архитектурных решений
	$(POETRY) run pytest \
		tests/unit/architecture/test_adr_documents.py \
		-v


# ======================== Architecture Failure
test-failure-model: ## Проверка модели отказов
	$(POETRY) run pytest \
		tests/unit/architecture/test_failure_model.py \
		-v


test-architecture: ## Проверка архитектуры AI Service
	$(POETRY) run pytest \
		tests/unit/architecture/ \
		-v

# ======================== Architecture Definition of Done
test-definition-of-done: ## Проверка критериев приёмки
	$(POETRY) run pytest \
		tests/unit/architecture/test_definition_of_done.py \
		-v

# ======================== Architecture all commands
check-stage-a: ## Проверка результатов этапа A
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
	$(POETRY) run pytest \
		tests/unit/architecture/ \
		tests/unit/domain/research/ \
		-v

# ======================== Python Runtime
runtime-info: ## Информация о Python Runtime
	$(POETRY) --version
	$(POETRY) run python --version
	$(POETRY) env info

install-dev: ## Установка development-зависимостей
	$(POETRY) sync --no-root --with dev

install-production: ## Установка production-зависимостей
	$(POETRY) sync --no-root --only main

check-lock: ## Проверка Poetry Lock
	$(POETRY) check --lock

check-runtime: ## Проверка production runtime
	$(POETRY) run python scripts/check_runtime.py

check-runtime-dev: ## Проверка development runtime
	$(POETRY) run python scripts/check_runtime.py --with-dev

test-runtime: ## Тестирование Python Runtime
	$(POETRY) run pytest tests/unit/runtime/ -v

audit-dependencies: ## Аудит безопасности зависимостей
	$(POETRY) run python -m pip_audit \
		--local \
		--strict

check-runtime-all: ## Полная проверка Python Runtime
	$(POETRY) check --lock
	$(POETRY) run python scripts/check_runtime.py --with-dev
	$(POETRY) run pytest tests/unit/runtime/ -v

# ======================== Configuration
check-config: ## Проверка конфигурации AI Service
	$(POETRY) run python -c \
		"from src.core import settings; print('Configuration valid:', settings.APP_ROLE)"


test-config: ## Тестирование конфигурации
	$(POETRY) run pytest \
		tests/unit/core/test_config.py \
		-v

# ======================== Structured Logging
test-logging: ## Проверка структурированного логирования
	$(POETRY) run pytest \
		tests/unit/observability/ \
		-v

check-logging: ## Проверка кода логирования
	$(POETRY) run ruff check \
		src/observability/ \
		tests/unit/observability/
	$(POETRY) run ruff format --check \
		src/observability/ \
		tests/unit/observability/
	$(POETRY) run pytest \
		tests/unit/observability/ \
		-q

# ======================== Infrastructure
test-infrastructure-unit: ## Unit-тесты инфраструктуры
	$(POETRY) run pytest \
		tests/unit/infrastructure/ \
		tests/unit/core/test_lifespan.py \
		-v

test-infrastructure-up: ## Запустить тестовые PostgreSQL и Redis
	$(INFRA_TEST_COMPOSE) up -d --wait

test-infrastructure-down: ## Остановить тестовую инфраструктуру
	$(INFRA_TEST_COMPOSE) down

test-infrastructure-logs: ## Логи тестовой инфраструктуры
	$(INFRA_TEST_COMPOSE) logs --tail=100

test-infrastructure-integration: test-infrastructure-up ## Интеграционные тесты PostgreSQL и Redis
	RUN_INFRASTRUCTURE_TESTS=1 \
	APP_ENV=testing \
	APP_ROLE=api \
	POSTGRES_HOST=127.0.0.1 \
	POSTGRES_PORT=25432 \
	POSTGRES_DB=ai_test \
	POSTGRES_USER=ai_test \
	POSTGRES_PASSWORD=ai_test_password \
	LLM_ENABLED=false \
	GRAPH_ENABLED=false \
	$(POETRY) run pytest \
		tests/integration/infrastructure/ \
		-v

test-infrastructure: test-infrastructure-unit test-infrastructure-integration ## Все инфраструктурные тесты
