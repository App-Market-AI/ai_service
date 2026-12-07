from typing import Self

from pydantic import model_validator
from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict,
)

from src.core.settings.analytics import AnalyticsSettings
from src.core.settings.application import ApplicationSettings
from src.core.settings.capacity import CapacitySettings
from src.core.settings.enums import (
    AppEnvironment,
    ProcessRole,
)
from src.core.settings.graph import GraphSettings
from src.core.settings.grpc import (
    GrpcSettings,
    StreamingSettings,
)
from src.core.settings.llm import LLMSettings
from src.core.settings.logging import LoggingSettings
from src.core.settings.observability import ObservabilitySettings
from src.core.settings.postgres import PostgresSettings
from src.core.settings.postgres_runtime import (
    PostgresRuntimeSettings,
)
from src.core.settings.redis import RedisSettings
from src.core.settings.research import (
    ResearchSettings,
    RetentionSettings,
)
from src.core.settings.security import SecuritySettings
from src.core.settings.worker import (
    SweeperSettings,
    WorkerSettings,
)


class AppSettings(
    BaseSettings,
    ApplicationSettings,
    PostgresSettings,
    RedisSettings,
    GrpcSettings,
    LoggingSettings,
    ResearchSettings,
    WorkerSettings,
    SweeperSettings,
    CapacitySettings,
    AnalyticsSettings,
    LLMSettings,
    GraphSettings,
    StreamingSettings,
    RetentionSettings,
    ObservabilitySettings,
    SecuritySettings,
    PostgresRuntimeSettings,
):
    """Общая конфигурация AI Service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        validate_default=True,
        hide_input_in_errors=True,
        frozen=True,
    )

    @model_validator(mode="after")
    def validate_production_security(self) -> Self:
        """Запрещает запуск production API без аутентификации."""
        if self.APP_ROLE != ProcessRole.API:
            return self

        if self.APP_ENV in {
            AppEnvironment.STAGING,
            AppEnvironment.PRODUCTION,
        }:
            if not self.SERVICE_AUTH_ENABLED:
                raise ValueError("Service authentication is required")

            if not self.GRPC_TLS_ENABLED:
                raise ValueError("gRPC TLS is required")

        return self

    @model_validator(mode="after")
    def validate_postgres_settings(self) -> Self:
        """Проверяет взаимосвязанные настройки PostgreSQL."""
        if self.POSTGRES_LOCK_TIMEOUT_MS > self.POSTGRES_STATEMENT_TIMEOUT_MS:
            raise ValueError(
                "POSTGRES_LOCK_TIMEOUT_MS must be <= POSTGRES_STATEMENT_TIMEOUT_MS"
            )

        return self

    @model_validator(mode="after")
    def validate_finalization_settings(self) -> Self:
        """Проверяет согласованность Finalization Runtime."""
        if not self.POSTGRES_FINALIZATION_ENABLED:
            return self

        if self.APP_ROLE != ProcessRole.API:
            raise ValueError(
                "Finalization runtime requires APP_ROLE=api",
            )

        if not self.POSTGRES_RUNTIME_ENABLED:
            raise ValueError(
                "Finalization requires PostgreSQL runtime security",
            )

        if not self.POSTGRES_EXECUTION_ENABLED:
            raise ValueError(
                "Finalization requires Execution Runtime",
            )

        if not self.POSTGRES_CLAIM_ENABLED:
            raise ValueError(
                "Finalization requires Transactional Claim",
            )

        if not self.SERVICE_AUTH_ENABLED:
            raise ValueError(
                "Finalization requires service authentication",
            )

        if not self.GRPC_TLS_ENABLED:
            raise ValueError(
                "Finalization requires gRPC TLS",
            )

        return self

    @model_validator(mode="after")
    def validate_research_settings(self) -> Self:
        """Проверяет default и maximum лимиты исследования."""
        limits = (
            (
                self.DEFAULT_RUN_DEADLINE_SECONDS,
                self.MAX_RUN_DEADLINE_SECONDS,
                "DEFAULT_RUN_DEADLINE_SECONDS",
                "MAX_RUN_DEADLINE_SECONDS",
            ),
            (
                self.DEFAULT_RUN_MAX_COST_USD,
                self.MAX_RUN_COST_USD,
                "DEFAULT_RUN_MAX_COST_USD",
                "MAX_RUN_COST_USD",
            ),
            (
                self.DEFAULT_RUN_MAX_LLM_CALLS,
                self.MAX_RUN_LLM_CALLS,
                "DEFAULT_RUN_MAX_LLM_CALLS",
                "MAX_RUN_LLM_CALLS",
            ),
            (
                self.DEFAULT_RUN_MAX_TOOL_CALLS,
                self.MAX_RUN_TOOL_CALLS,
                "DEFAULT_RUN_MAX_TOOL_CALLS",
                "MAX_RUN_TOOL_CALLS",
            ),
        )

        for default, maximum, default_name, maximum_name in limits:
            if default > maximum:
                raise ValueError(f"{default_name} must be <= {maximum_name}")

        if self.DEFAULT_RUN_MAX_TOTAL_TOKENS > self.MAX_RUN_TOTAL_TOKENS:
            raise ValueError(
                "DEFAULT_RUN_MAX_TOTAL_TOKENS must not exceed MAX_RUN_TOTAL_TOKENS"
            )

        return self

    @model_validator(mode="after")
    def validate_worker_settings(self) -> Self:
        """Проверяет lease, heartbeat и конкурентность Worker."""
        if self.WORKER_HEARTBEAT_SECONDS >= self.WORKER_LEASE_SECONDS:
            raise ValueError("WORKER_HEARTBEAT_SECONDS must be < WORKER_LEASE_SECONDS")

        if (
            self.WORKER_HEARTBEAT_SECONDS + self.WORKER_LEASE_SAFETY_MARGIN_SECONDS
            >= self.WORKER_LEASE_SECONDS
        ):
            raise ValueError(
                "Heartbeat interval and lease safety margin must fit inside the lease"
            )

        if self.WORKER_CLAIM_BATCH_SIZE > self.WORKER_MAX_ACTIVE_RUNS:
            raise ValueError(
                "WORKER_CLAIM_BATCH_SIZE must be <= WORKER_MAX_ACTIVE_RUNS"
            )

        return self

    @model_validator(mode="after")
    def validate_capacity_settings(self) -> Self:
        """Проверяет локальные и глобальные ограничения."""
        capacity_groups = (
            (
                "TENANT",
                self.TENANT_MAX_ACTIVE_RUNS,
                self.TENANT_MAX_PENDING_RUNS,
                self.TENANT_MAX_OUTSTANDING_RUNS,
            ),
            (
                "GLOBAL",
                self.GLOBAL_MAX_ACTIVE_RUNS,
                self.GLOBAL_MAX_PENDING_RUNS,
                self.GLOBAL_MAX_OUTSTANDING_RUNS,
            ),
        )

        for prefix, active, pending, outstanding in capacity_groups:
            if outstanding < max(active, pending):
                raise ValueError(
                    f"{prefix}_MAX_OUTSTANDING_RUNS must be >= "
                    f"individual {prefix} capacity limits"
                )

        tenant_global_limits = (
            (
                self.TENANT_MAX_ACTIVE_RUNS,
                self.GLOBAL_MAX_ACTIVE_RUNS,
                "ACTIVE",
            ),
            (
                self.TENANT_MAX_PENDING_RUNS,
                self.GLOBAL_MAX_PENDING_RUNS,
                "PENDING",
            ),
            (
                self.TENANT_MAX_OUTSTANDING_RUNS,
                self.GLOBAL_MAX_OUTSTANDING_RUNS,
                "OUTSTANDING",
            ),
        )

        for tenant_limit, global_limit, name in tenant_global_limits:
            if tenant_limit > global_limit:
                raise ValueError(
                    f"TENANT_MAX_{name}_RUNS must be <= GLOBAL_MAX_{name}_RUNS"
                )

        if self.SCHEDULER_DEFAULT_TENANT_WEIGHT > self.SCHEDULER_MAX_TENANT_WEIGHT:
            raise ValueError("Default tenant weight exceeds maximum tenant weight")

        return self

    @model_validator(mode="after")
    def validate_rebalancer_settings(self) -> Self:
        """Проверяет согласованность настроек Capacity Rebalancer."""
        if (
            self.CAPACITY_REBALANCER_DONOR_PRESSURE_PERCENT
            >= self.CAPACITY_REBALANCER_TARGET_PRESSURE_PERCENT
        ):
            raise ValueError(
                "Rebalancer donor pressure must be lower than target pressure"
            )

        if (
            self.CAPACITY_REBALANCER_TIMEOUT_SECONDS
            >= self.CAPACITY_REBALANCER_INTERVAL_SECONDS
        ):
            raise ValueError("Rebalancer timeout must be lower than interval")

        return self

    @model_validator(mode="after")
    def validate_analytics_settings(self) -> Self:
        """Проверяет retry policy и Circuit Breaker."""
        if (
            self.ANALYTICS_RETRY_MIN_BACKOFF_SECONDS
            > self.ANALYTICS_RETRY_MAX_BACKOFF_SECONDS
        ):
            raise ValueError("Analytics minimum backoff must be <= maximum backoff")

        if self.ANALYTICS_BREAKER_MIN_REQUESTS > self.ANALYTICS_BREAKER_WINDOW_SIZE:
            raise ValueError(
                "ANALYTICS_BREAKER_MIN_REQUESTS must be <= "
                "ANALYTICS_BREAKER_WINDOW_SIZE"
            )

        return self

    @model_validator(mode="after")
    def validate_llm_settings(self) -> Self:
        """Проверяет конфигурацию платных LLM-вызовов."""
        if self.APP_ROLE != ProcessRole.WORKER:
            return self

        if not self.LLM_ENABLED:
            return self

        if (
            self.OPENROUTER_API_KEY is None
            or not self.OPENROUTER_API_KEY.get_secret_value().strip()
        ):
            raise ValueError(
                "OPENROUTER_API_KEY is required when LLM is enabled for Worker"
            )

        if self.OPENROUTER_BASE_URL.scheme != "https":
            raise ValueError("OPENROUTER_BASE_URL must use HTTPS")

        if (
            self.OPENROUTER_BASE_URL.host != "openrouter.ai"
            or self.OPENROUTER_BASE_URL.username is not None
            or self.OPENROUTER_BASE_URL.password is not None
        ):
            raise ValueError(
                "OPENROUTER_BASE_URL must reference the approved OpenRouter endpoint"
            )

        required_models = {
            "LLM_TRIAGE_MODEL": self.LLM_TRIAGE_MODEL,
            "LLM_ANALYST_MODEL": self.LLM_ANALYST_MODEL,
            "LLM_SYNTHESIZER_MODEL": self.LLM_SYNTHESIZER_MODEL,
            "LLM_REVIEWER_MODEL": self.LLM_REVIEWER_MODEL,
        }

        for name, model in required_models.items():
            if model is None or not model.strip():
                raise ValueError(f"{name} is required when LLM is enabled")

        if not self.LLM_GLOBAL_RATE_LIMITER_ENABLED:
            raise ValueError(
                "Global LLM rate limiter cannot be disabled for paid Worker execution"
            )

        if self.LLM_RPM_LIMIT is None:
            raise ValueError("LLM_RPM_LIMIT is required")

        if self.LLM_TPM_LIMIT is None:
            raise ValueError("LLM_TPM_LIMIT is required")

        if self.LLM_FALLBACK_ENABLED and (
            self.LLM_FALLBACK_MODEL is None or not self.LLM_FALLBACK_MODEL.strip()
        ):
            raise ValueError("LLM_FALLBACK_MODEL is required when fallback is enabled")

        return self

    @model_validator(mode="after")
    def validate_graph_settings(self) -> Self:
        """Проверяет ограничения LangGraph."""
        if self.GRAPH_MIN_VERIFIED_REVIEWS > self.GRAPH_MAX_EVIDENCE_PER_APP:
            raise ValueError("Minimum verified reviews exceed evidence limit")

        if self.GRAPH_MAX_RAG_CONTEXT_TOKENS > self.LLM_MAX_INPUT_TOKENS:
            raise ValueError(
                "GRAPH_MAX_RAG_CONTEXT_TOKENS must be <= LLM_MAX_INPUT_TOKENS"
            )

        if self.APP_ROLE == ProcessRole.WORKER and self.GRAPH_ENABLED:
            if not self.ANALYTICS_CLIENT_ENABLED:
                raise ValueError(
                    "Analytics Client is required when the research graph is enabled"
                )

            if not self.GRAPH_CHECKPOINT_ENABLED:
                raise ValueError(
                    "Persistent checkpoints are required "
                    "when the research graph is enabled"
                )

        return self

    @model_validator(mode="after")
    def validate_streaming_settings(self) -> Self:
        """Проверяет ограничения WatchRun Streaming."""
        if not self.GRPC_WATCH_ENABLED:
            return self

        if self.GRPC_MAX_WATCH_STREAMS_PER_TENANT > self.GRPC_MAX_WATCH_STREAMS:
            raise ValueError("Per-tenant WatchRun limit exceeds total stream limit")

        required_rpcs = self.GRPC_MAX_WATCH_STREAMS + self.GRPC_RESERVED_UNARY_RPCS

        if self.GRPC_MAX_CONCURRENT_RPCS < required_rpcs:
            raise ValueError(
                "GRPC_MAX_CONCURRENT_RPCS must be >= "
                "WatchRun streams + reserved unary RPCs"
            )

        return self

    @model_validator(mode="after")
    def validate_observability_settings(self) -> Self:
        """Проверяет настройки трассировки."""
        if self.OTEL_ENABLED and self.OTEL_EXPORTER_OTLP_ENDPOINT is None:
            raise ValueError(
                "OTEL_EXPORTER_OTLP_ENDPOINT is required when OTEL is enabled"
            )

        if (
            self.APP_ROLE == ProcessRole.WORKER
            and self.LANGSMITH_TRACING
            and (
                self.LANGSMITH_API_KEY is None
                or not self.LANGSMITH_API_KEY.get_secret_value().strip()
            )
        ):
            raise ValueError(
                "LANGSMITH_API_KEY is required when LangSmith tracing is enabled"
            )

        return self

    @model_validator(mode="after")
    def validate_production_settings(self) -> Self:
        """Запрещает небезопасные production-настройки."""
        if self.APP_ENV != AppEnvironment.PRODUCTION:
            return self

        forbidden_flags = {
            "APP_DEBUG": self.APP_DEBUG,
            "POSTGRES_ECHO": self.POSTGRES_ECHO,
            "GRPC_REFLECTION_ENABLED": self.GRPC_REFLECTION_ENABLED,
            "LANGSMITH_TRACE_INPUTS": self.LANGSMITH_TRACE_INPUTS,
            "LANGSMITH_TRACE_OUTPUTS": self.LANGSMITH_TRACE_OUTPUTS,
        }

        for name, enabled in forbidden_flags.items():
            if enabled:
                raise ValueError(f"{name} cannot be enabled in production")

        if not self.LOG_REDACT_SECRETS:
            raise ValueError("LOG_REDACT_SECRETS is required in production")

        if not self.LOG_JSON:
            raise ValueError("LOG_JSON is required in production")

        return self


settings = AppSettings()
