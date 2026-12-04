import os
from decimal import Decimal
from importlib import import_module
from unittest.mock import patch

import pytest
from pydantic import SecretStr, ValidationError

from src.core.config import AppSettings

BASE_ENV = {
    "POSTGRES_HOST": "localhost",
    "POSTGRES_PORT": "5432",
    "POSTGRES_DB": "ai_test",
    "POSTGRES_USER": "ai_test",
    "POSTGRES_PASSWORD": "test-password",
}


@pytest.fixture
def settings_class(monkeypatch, tmp_path):
    """Загружает класс настроек в контролируемом окружении."""
    monkeypatch.chdir(tmp_path)

    with patch.dict(
        os.environ,
        BASE_ENV,
        clear=True,
    ):
        config_module = import_module("src.core.config")

        yield config_module.AppSettings


@pytest.fixture
def create_settings(settings_class):
    """Создаёт экземпляры настроек без чтения локального .env."""

    def factory(**overrides):
        return settings_class(
            _env_file=None,
            **overrides,
        )

    return factory


def test_default_settings(create_settings):
    """Проверяет основные настройки по умолчанию."""
    settings = create_settings()

    assert settings.APP_NAME == "ai-service"

    assert settings.APP_ROLE == "api"

    assert settings.GRPC_PORT == 40003

    assert settings.WORKER_LEASE_SECONDS == 60

    assert settings.WORKER_HEARTBEAT_SECONDS == 15

    assert settings.DEFAULT_RUN_MAX_COST_USD == Decimal("0.05")

    assert settings.RESEARCH_RETENTION_DAYS == 30


def test_missing_postgres_settings(
    settings_class,
    monkeypatch,
):
    """Проверяет отсутствие обязательных PostgreSQL-настроек."""
    monkeypatch.delenv(
        "POSTGRES_PASSWORD",
        raising=False,
    )

    with pytest.raises(
        ValidationError,
        match="POSTGRES_PASSWORD",
    ):
        settings_class(
            _env_file=None,
        )


def test_postgres_url(create_settings):
    """Проверяет создание PostgreSQL URL."""
    settings = create_settings(POSTGRES_PASSWORD="password@:/#123")

    url = settings.postgres_url

    assert url.drivername == "postgresql+asyncpg"

    assert url.host == "localhost"

    assert url.database == "ai_test"

    assert url.username == "ai_test"

    assert url.password == "password@:/#123"


def test_postgres_password_is_secret(create_settings):
    """Проверяет безопасное представление пароля."""
    settings = create_settings(
        POSTGRES_PASSWORD="very-secret-password",
    )

    assert isinstance(
        settings.POSTGRES_PASSWORD,
        SecretStr,
    )

    assert "very-secret-password" not in repr(
        settings.POSTGRES_PASSWORD,
    )

    assert "very-secret-password" not in repr(
        settings,
    )


def test_postgres_connection_capacity(create_settings):
    """Проверяет максимальное количество соединений."""
    settings = create_settings(
        POSTGRES_POOL_SIZE=10,
        POSTGRES_MAX_OVERFLOW=5,
    )

    assert settings.postgres_max_connections == 15


@pytest.mark.parametrize(
    "overrides",
    [
        {"APP_ROLE": "unknown"},
        {"APP_ENV": "unknown"},
        {"POSTGRES_HOST": ""},
        {"POSTGRES_PORT": 0},
        {"POSTGRES_PORT": 65536},
        {"POSTGRES_PASSWORD": ""},
        {"POSTGRES_POOL_SIZE": 0},
        {"POSTGRES_MAX_OVERFLOW": -1},
        {"POSTGRES_POOL_TIMEOUT": -1},
        {"POSTGRES_CONNECT_TIMEOUT": 0},
        {"POSTGRES_COMMAND_TIMEOUT": float("inf")},
        {"POSTGRES_LOCK_TIMEOUT_MS": 0},
        {"REDIS_PORT": 0},
        {"REDIS_DB": -1},
        {"REDIS_MAX_CONNECTIONS": 0},
        {"REDIS_SOCKET_TIMEOUT": -1},
        {"GRPC_PORT": 1234},
        {"GRPC_MAX_CONCURRENT_RPCS": 0},
        {"GRPC_SHUTDOWN_GRACE": -1},
        {"LOG_LEVEL": "UNKNOWN"},
        {"LOG_QUEUE_SIZE": 0},
        {"DEFAULT_RUN_MAX_COST_USD": "-0.05"},
        {"DEFAULT_RUN_MAX_COST_USD": "NaN"},
        {"DEFAULT_RUN_MAX_COST_USD": "Infinity"},
        {"MAX_RUN_COST_USD": "-1"},
        {"WORKER_MAX_ACTIVE_RUNS": 0},
        {"WORKER_LEASE_SECONDS": 0},
        {"WORKER_HEARTBEAT_SECONDS": 0},
        {"WORKER_MAX_ATTEMPTS": 0},
        {"SWEEPER_INTERVAL_SECONDS": -1},
        {"ANALYTICS_RPC_TIMEOUT_SECONDS": 0},
        {"ANALYTICS_MAX_RETRIES": 2},
        {"ANALYTICS_VERIFY_BATCH_SIZE": 51},
        {"ANALYTICS_BREAKER_FAILURE_THRESHOLD": 1.5},
        {"LLM_MAX_CONCURRENCY": 0},
        {"LLM_MAX_INPUT_TOKENS": 0},
        {"LLM_MAX_RETRIES": 2},
        {"GRAPH_MAX_STEPS": 0},
        {"GRAPH_MAX_REVISIONS": 2},
        {"GRAPH_MAX_PARALLEL_BRANCHES": 0},
        {"RESEARCH_RETENTION_DAYS": 0},
        {"OTEL_TRACE_SAMPLE_RATE": 1.1},
    ],
)
def test_invalid_settings(
    create_settings,
    overrides,
):
    """Проверяет отклонение некорректных настроек."""
    with pytest.raises(ValidationError):
        create_settings(**overrides)


@pytest.mark.parametrize(
    ("overrides", "expected_error"),
    [
        (
            {
                "WORKER_LEASE_SECONDS": 15,
                "WORKER_HEARTBEAT_SECONDS": 15,
            },
            "WORKER_HEARTBEAT_SECONDS",
        ),
        (
            {
                "WORKER_LEASE_SECONDS": 20,
                "WORKER_HEARTBEAT_SECONDS": 15,
                "WORKER_LEASE_SAFETY_MARGIN_SECONDS": 5,
            },
            "lease safety margin",
        ),
        (
            {
                "WORKER_MAX_ACTIVE_RUNS": 5,
                "WORKER_CLAIM_BATCH_SIZE": 10,
            },
            "WORKER_CLAIM_BATCH_SIZE",
        ),
        (
            {
                "DEFAULT_RUN_MAX_COST_USD": "0.20",
                "MAX_RUN_COST_USD": "0.10",
            },
            "DEFAULT_RUN_MAX_COST_USD",
        ),
        (
            {
                "DEFAULT_RUN_DEADLINE_SECONDS": 300,
                "MAX_RUN_DEADLINE_SECONDS": 120,
            },
            "DEFAULT_RUN_DEADLINE_SECONDS",
        ),
        (
            {
                "TENANT_MAX_OUTSTANDING_RUNS": 3,
            },
            "TENANT_MAX_OUTSTANDING_RUNS",
        ),
        (
            {
                "TENANT_MAX_ACTIVE_RUNS": 10,
                "GLOBAL_MAX_ACTIVE_RUNS": 5,
            },
            "TENANT_MAX_ACTIVE_RUNS",
        ),
        (
            {
                "ANALYTICS_BREAKER_MIN_REQUESTS": 30,
                "ANALYTICS_BREAKER_WINDOW_SIZE": 20,
            },
            "ANALYTICS_BREAKER_MIN_REQUESTS",
        ),
        (
            {
                "ANALYTICS_RETRY_MIN_BACKOFF_SECONDS": 1,
                "ANALYTICS_RETRY_MAX_BACKOFF_SECONDS": 0.3,
            },
            "minimum backoff",
        ),
        (
            {
                "GRAPH_MIN_VERIFIED_REVIEWS": 50,
                "GRAPH_MAX_EVIDENCE_PER_APP": 30,
            },
            "Minimum verified reviews",
        ),
        (
            {
                "GRAPH_MAX_RAG_CONTEXT_TOKENS": 20000,
            },
            "GRAPH_MAX_RAG_CONTEXT_TOKENS",
        ),
        (
            {
                "POSTGRES_LOCK_TIMEOUT_MS": 3000,
                "POSTGRES_STATEMENT_TIMEOUT_MS": 2000,
            },
            "POSTGRES_LOCK_TIMEOUT_MS",
        ),
    ],
)
def test_cross_field_validation(
    create_settings,
    overrides,
    expected_error,
):
    """Проверяет взаимосвязанные настройки."""
    with pytest.raises(
        ValidationError,
        match=expected_error,
    ):
        create_settings(**overrides)


@pytest.mark.parametrize(
    "role",
    [
        "api",
        "sweeper",
        "migrate",
    ],
)
def test_non_worker_roles_do_not_require_llm_credentials(
    create_settings,
    role,
):
    """Проверяет запуск вспомогательных процессов без LLM Key."""
    settings = create_settings(
        APP_ROLE=role,
        LLM_ENABLED=True,
        OPENROUTER_API_KEY=None,
    )

    assert settings.APP_ROLE == role

    assert settings.OPENROUTER_API_KEY is None


def test_worker_with_disabled_llm(create_settings):
    """Проверяет конфигурацию Worker без платных LLM."""
    settings = create_settings(
        APP_ROLE="worker",
        LLM_ENABLED=False,
    )

    assert settings.LLM_ENABLED is False


@pytest.fixture
def paid_worker_config():
    """Возвращает тестовую конфигурацию платного Worker."""
    return {
        "APP_ROLE": "worker",
        "LLM_ENABLED": True,
        "OPENROUTER_API_KEY": "test-api-key",
        "LLM_TRIAGE_MODEL": "test/triage",
        "LLM_ANALYST_MODEL": "test/analyst",
        "LLM_SYNTHESIZER_MODEL": "test/synthesizer",
        "LLM_REVIEWER_MODEL": "test/reviewer",
        "LLM_RPM_LIMIT": 60,
        "LLM_TPM_LIMIT": 100000,
        "LLM_GLOBAL_RATE_LIMITER_ENABLED": True,
    }


def test_valid_paid_worker(
    create_settings,
    paid_worker_config,
):
    """Проверяет валидную конфигурацию платного Worker."""
    settings = create_settings(
        **paid_worker_config,
    )

    assert settings.LLM_ENABLED is True

    assert settings.LLM_RPM_LIMIT == 60

    assert settings.OPENROUTER_API_KEY is not None


@pytest.mark.parametrize(
    ("overrides", "expected_error"),
    [
        (
            {"OPENROUTER_API_KEY": None},
            "OPENROUTER_API_KEY",
        ),
        (
            {"OPENROUTER_API_KEY": ""},
            "OPENROUTER_API_KEY",
        ),
        (
            {"LLM_TRIAGE_MODEL": None},
            "LLM_TRIAGE_MODEL",
        ),
        (
            {"LLM_ANALYST_MODEL": None},
            "LLM_ANALYST_MODEL",
        ),
        (
            {"LLM_SYNTHESIZER_MODEL": None},
            "LLM_SYNTHESIZER_MODEL",
        ),
        (
            {"LLM_REVIEWER_MODEL": None},
            "LLM_REVIEWER_MODEL",
        ),
        (
            {"LLM_RPM_LIMIT": None},
            "LLM_RPM_LIMIT",
        ),
        (
            {"LLM_TPM_LIMIT": None},
            "LLM_TPM_LIMIT",
        ),
        (
            {"LLM_GLOBAL_RATE_LIMITER_ENABLED": False},
            "rate limiter",
        ),
        (
            {"LLM_FALLBACK_ENABLED": True},
            "LLM_FALLBACK_MODEL",
        ),
        (
            {
                "OPENROUTER_BASE_URL": ("http://openrouter.ai/api/v1"),
            },
            "HTTPS",
        ),
        (
            {
                "OPENROUTER_BASE_URL": ("https://example.com/api/v1"),
            },
            "approved OpenRouter endpoint",
        ),
    ],
)
def test_invalid_paid_worker(
    create_settings,
    paid_worker_config,
    overrides,
    expected_error,
):
    """Проверяет fail-fast запуск платного Worker."""
    config = {
        **paid_worker_config,
        **overrides,
    }

    with pytest.raises(
        ValidationError,
        match=expected_error,
    ):
        create_settings(**config)


def test_watch_disabled_with_current_grpc_limit(
    create_settings,
):
    """Проверяет совместимость с текущим gRPC Server."""
    settings = create_settings(
        GRPC_WATCH_ENABLED=False,
        GRPC_MAX_CONCURRENT_RPCS=100,
    )

    assert settings.GRPC_MAX_CONCURRENT_RPCS == 100


def test_watch_requires_sufficient_rpc_capacity(
    create_settings,
):
    """Проверяет достаточность ёмкости gRPC для стриминга."""
    with pytest.raises(
        ValidationError,
        match="GRPC_MAX_CONCURRENT_RPCS",
    ):
        create_settings(
            GRPC_WATCH_ENABLED=True,
            GRPC_MAX_CONCURRENT_RPCS=100,
        )


def test_valid_watch_configuration(create_settings):
    """Проверяет конфигурацию будущего WatchRun."""
    settings = create_settings(
        GRPC_WATCH_ENABLED=True,
        GRPC_MAX_CONCURRENT_RPCS=2100,
        GRPC_MAX_WATCH_STREAMS=2000,
        GRPC_RESERVED_UNARY_RPCS=100,
    )

    assert settings.GRPC_WATCH_ENABLED is True


def test_graph_requires_analytics(create_settings):
    """Проверяет обязательность Analytics для графа."""
    with pytest.raises(
        ValidationError,
        match="Analytics Client is required",
    ):
        create_settings(
            APP_ROLE="worker",
            GRAPH_ENABLED=True,
            ANALYTICS_CLIENT_ENABLED=False,
        )


def test_graph_requires_checkpoints(create_settings):
    """Проверяет обязательность постоянных checkpoints."""
    with pytest.raises(
        ValidationError,
        match="Persistent checkpoints",
    ):
        create_settings(
            APP_ROLE="worker",
            GRAPH_ENABLED=True,
            ANALYTICS_CLIENT_ENABLED=True,
            GRAPH_CHECKPOINT_ENABLED=False,
        )


def test_otel_requires_endpoint(create_settings):
    """Проверяет настройки экспортера OpenTelemetry."""
    with pytest.raises(
        ValidationError,
        match="OTEL_EXPORTER_OTLP_ENDPOINT",
    ):
        create_settings(
            OTEL_ENABLED=True,
            OTEL_EXPORTER_OTLP_ENDPOINT=None,
        )


def test_langsmith_requires_api_key(create_settings):
    """Проверяет обязательность ключа LangSmith."""
    with pytest.raises(
        ValidationError,
        match="LANGSMITH_API_KEY",
    ):
        create_settings(
            APP_ROLE="worker",
            LANGSMITH_TRACING=True,
            LANGSMITH_API_KEY=None,
        )


@pytest.mark.parametrize(
    "unsafe_flag",
    [
        "APP_DEBUG",
        "POSTGRES_ECHO",
        "GRPC_REFLECTION_ENABLED",
        "LANGSMITH_TRACE_INPUTS",
        "LANGSMITH_TRACE_OUTPUTS",
    ],
)
def test_production_rejects_unsafe_flags(
    create_settings,
    unsafe_flag,
):
    """Проверяет запрет небезопасных production-флагов."""
    with pytest.raises(
        ValidationError,
        match=unsafe_flag,
    ):
        create_settings(
            APP_ENV="production",
            LOG_JSON=True,
            **{unsafe_flag: True},
        )


def test_production_requires_log_redaction(
    create_settings,
):
    """Проверяет обязательность маскирования секретов."""
    with pytest.raises(
        ValidationError,
        match="LOG_REDACT_SECRETS",
    ):
        create_settings(
            APP_ENV="production",
            LOG_JSON=True,
            LOG_REDACT_SECRETS=False,
        )


def test_valid_production_configuration(create_settings):
    """Проверяет валидную production-конфигурацию."""
    settings = create_settings(
        APP_ENV="production",
        APP_DEBUG=False,
        POSTGRES_ECHO=False,
        GRPC_REFLECTION_ENABLED=False,
        LOG_JSON=True,
        LOG_REDACT_SECRETS=True,
    )

    assert settings.APP_ENV == "production"


def test_settings_are_immutable(create_settings):
    """Проверяет защиту настроек от изменения."""
    settings = create_settings()

    with pytest.raises(ValidationError):
        settings.GRPC_PORT = 40004


def test_validation_error_hides_secret_input(
    create_settings,
):
    """Проверяет отсутствие пароля в строке ошибки."""
    password = "do-not-expose-this-password"

    with pytest.raises(ValidationError) as exc_info:
        create_settings(
            POSTGRES_PASSWORD=password,
            WORKER_HEARTBEAT_SECONDS=100,
        )

    assert password not in str(exc_info.value)


def test_invalid_total_token_limits(
    monkeypatch,
):
    """Проверяет согласованность token limits."""
    monkeypatch.setenv(
        "DEFAULT_RUN_MAX_TOTAL_TOKENS",
        "100001",
    )

    monkeypatch.setenv(
        "MAX_RUN_TOTAL_TOKENS",
        "100000",
    )

    with pytest.raises(ValidationError):
        AppSettings()


def test_valid_total_token_limits(
    monkeypatch,
):
    """Проверяет корректную конфигурацию token limits."""
    monkeypatch.setenv(
        "DEFAULT_RUN_MAX_TOTAL_TOKENS",
        "50000",
    )

    monkeypatch.setenv(
        "MAX_RUN_TOTAL_TOKENS",
        "100000",
    )

    config = AppSettings()

    assert config.DEFAULT_RUN_MAX_TOTAL_TOKENS == 50_000

    assert config.MAX_RUN_TOTAL_TOKENS == 100_000
