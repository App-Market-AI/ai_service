import asyncio

from ai.v1 import (
    ai_execution_pb2,
    ai_execution_pb2_grpc,
    ai_service_pb2,
    ai_service_pb2_grpc,
)
from grpc_health.v1 import (
    health,
    health_pb2_grpc,
)

import grpc
from src.core import settings
from src.core.config import AppSettings
from src.core.settings.enums import AppEnvironment
from src.observability import get_logger
from src.presentation.grpc.health import (
    GrpcHealthMonitor,
    ReadinessProbe,
)
from src.presentation.grpc.interceptors import (
    ErrorMappingInterceptor,
    ExecutionContextInterceptor,
    LoggingInterceptor,
    RequestContextInterceptor,
)
from src.presentation.grpc.servicers import (
    AIExecutionServicer,
    AIService,
)
from src.security.service_token import (
    ServiceTokenValidator,
)
from src.security.trusted_keys import TrustedKeyRegistry

logger = get_logger(__name__)


AI_SERVICE_NAME = ai_service_pb2.DESCRIPTOR.services_by_name["AIService"].full_name
AI_EXECUTION_SERVICE_NAME = ai_execution_pb2.DESCRIPTOR.services_by_name[
    "AIExecutionService"
].full_name


class GrpcServer:
    """Управляет асинхронным gRPC-сервером AI Service."""

    def __init__(
        self,
        ai_service: AIService,
        *,
        config: AppSettings | None = None,
        readiness_probe: ReadinessProbe,
        enable_logging_interceptor: bool | None = None,
        address: str | None = None,
        execution_service: AIExecutionServicer | None = None,
    ) -> None:
        self._config = config if config is not None else settings

        self._ai_service = ai_service

        self._execution_service = execution_service

        self._readiness_probe = readiness_probe

        self._address = address or self._config.grpc_address

        interceptor_enabled = (
            self._config.GRPC_LOGGING_INTERCEPTOR_ENABLED
            if enable_logging_interceptor is None
            else enable_logging_interceptor
        )

        self._interceptor = (
            LoggingInterceptor(
                log_health_requests=(self._config.GRPC_LOG_HEALTH_REQUESTS),
            )
            if interceptor_enabled
            else None
        )

        token_validator = self._create_token_validator()

        if self._execution_service is not None:
            if token_validator is None:
                raise ValueError(
                    "Execution API requires service authentication",
                )

            if not self._config.GRPC_TLS_ENABLED:
                raise ValueError(
                    "Execution API requires gRPC TLS",
                )

        self._context_interceptor = RequestContextInterceptor(
            token_validator=token_validator,
        )

        self._execution_context_interceptor = ExecutionContextInterceptor(
            token_validator=token_validator,
        )

        self._error_interceptor = ErrorMappingInterceptor()

        self._server: grpc.aio.Server | None = None

        self._health_monitor: GrpcHealthMonitor | None = None

        self._bound_port: int | None = None

        self._lifecycle_lock = asyncio.Lock()

    def _bind_server(
        self,
        server: grpc.aio.Server,
    ) -> int:
        """Открывает порт gRPC с учётом требований TLS."""
        if not self._config.GRPC_TLS_ENABLED:
            if self._config.SERVICE_AUTH_ENABLED:
                raise RuntimeError("Service authentication requires TLS")

            if self._config.APP_ENV not in {
                AppEnvironment.DEVELOPMENT,
                AppEnvironment.TESTING,
            }:
                raise RuntimeError("Insecure gRPC is not permitted")

            return server.add_insecure_port(
                self._address,
            )

        certificate_path = self._config.GRPC_TLS_CERTIFICATE_PATH

        private_key_path = self._config.GRPC_TLS_PRIVATE_KEY_PATH

        if certificate_path is None or private_key_path is None:
            raise RuntimeError("Missing gRPC TLS configuration")

        credentials = grpc.ssl_server_credentials(
            [
                (
                    private_key_path.read_bytes(),
                    certificate_path.read_bytes(),
                )
            ],
        )

        return server.add_secure_port(
            self._address,
            credentials,
        )

    def _create_token_validator(
        self,
    ) -> ServiceTokenValidator | None:
        """Создаёт Validator из доверенной конфигурации."""
        if not self._config.SERVICE_AUTH_ENABLED:
            if self._config.APP_ENV not in {
                AppEnvironment.DEVELOPMENT,
                AppEnvironment.TESTING,
            }:
                raise ValueError("Service authentication is required")

            return None

        path = self._config.SERVICE_AUTH_TRUSTED_KEYS_PATH

        if path is None:
            raise ValueError("Trusted service keys are required")

        registry = TrustedKeyRegistry.from_file(path)

        return ServiceTokenValidator(
            registry,
            audience=self._config.SERVICE_AUTH_AUDIENCE,
            max_lifetime_seconds=(self._config.SERVICE_AUTH_MAX_TOKEN_LIFETIME_SECONDS),
            clock_skew_seconds=(self._config.SERVICE_AUTH_CLOCK_SKEW_SECONDS),
            max_token_length=(self._config.SERVICE_AUTH_MAX_TOKEN_LENGTH),
        )

    @property
    def server(self) -> grpc.aio.Server:
        """Возвращает инициализированный gRPC Server."""
        if self._server is None:
            raise RuntimeError("gRPC Server is not initialized")

        return self._server

    @property
    def initialized(self) -> bool:
        """Проверяет состояние lifecycle сервера."""
        return self._server is not None

    @property
    def bound_port(self) -> int:
        """Возвращает фактически открытый порт сервера."""
        if self._bound_port is None:
            raise RuntimeError("gRPC Server is not bound")

        return self._bound_port

    @property
    def ready(self) -> bool:
        """Возвращает состояние готовности сервера."""
        return self._health_monitor is not None and self._health_monitor.ready

    def get_interceptor(self) -> LoggingInterceptor | None:
        """Возвращает interceptor структурированного логирования."""
        return self._interceptor

    def _create_server(self) -> grpc.aio.Server:
        """Создаёт gRPC Server с ограничениями ресурсов."""
        interceptors: list[grpc.aio.ServerInterceptor] = []

        if self._interceptor is not None:
            interceptors.append(self._interceptor)

        interceptors.append(self._error_interceptor)

        interceptors.append(self._context_interceptor)

        interceptors.append(self._execution_context_interceptor)

        return grpc.aio.server(
            interceptors=tuple(interceptors),
            maximum_concurrent_rpcs=(self._config.GRPC_MAX_CONCURRENT_RPCS),
            options=[
                (
                    "grpc.max_send_message_length",
                    self._config.GRPC_MAX_SEND_MESSAGE_LENGTH,
                ),
                (
                    "grpc.max_receive_message_length",
                    self._config.GRPC_MAX_RECEIVE_MESSAGE_LENGTH,
                ),
                (
                    "grpc.so_reuseport",
                    0,
                ),
            ],
        )

    def _register_reflection(
        self,
        server: grpc.aio.Server,
    ) -> None:
        """Регистрирует reflection для доступных gRPC сервисов."""
        if not self._config.GRPC_REFLECTION_ENABLED:
            return

        if self._config.APP_ENV not in {
            AppEnvironment.DEVELOPMENT,
            AppEnvironment.TESTING,
        }:
            raise ValueError(
                "gRPC reflection is allowed only in development and testing",
            )

        from grpc_reflection.v1alpha import reflection

        service_names = [
            AI_SERVICE_NAME,
            "grpc.health.v1.Health",
            reflection.SERVICE_NAME,
        ]

        if self._execution_service is not None:
            service_names.append(
                AI_EXECUTION_SERVICE_NAME,
            )

        reflection.enable_server_reflection(
            tuple(service_names),
            server,
        )

    async def start(self) -> None:
        """Инициализирует и запускает gRPC Server."""
        async with self._lifecycle_lock:
            if self.initialized:
                return

            server = self._create_server()

            monitor: GrpcHealthMonitor | None = None

            try:
                ai_service_pb2_grpc.add_AIServiceServicer_to_server(
                    self._ai_service,
                    server,
                )

                if self._execution_service is not None:
                    ai_execution_pb2_grpc.add_AIExecutionServiceServicer_to_server(
                        self._execution_service,
                        server,
                    )

                health_servicer = health.aio.HealthServicer()

                health_pb2_grpc.add_HealthServicer_to_server(
                    health_servicer,
                    server,
                )

                monitor = GrpcHealthMonitor(
                    health_servicer=health_servicer,
                    service_name=AI_SERVICE_NAME,
                    readiness_probe=self._readiness_probe,
                    interval=(self._config.GRPC_HEALTH_CHECK_INTERVAL_SECONDS),
                    timeout=(self._config.GRPC_HEALTH_CHECK_TIMEOUT_SECONDS),
                    failure_threshold=(
                        self._config.GRPC_HEALTH_CHECK_FAILURE_THRESHOLD
                    ),
                    success_threshold=(
                        self._config.GRPC_HEALTH_CHECK_SUCCESS_THRESHOLD
                    ),
                    additional_service_names=(
                        (AI_EXECUTION_SERVICE_NAME,)
                        if self._execution_service is not None
                        else ()
                    ),
                )

                await monitor.initialize()

                self._register_reflection(server)

                bound_port = self._bind_server(server)

                if bound_port <= 0:
                    raise RuntimeError("Failed to bind gRPC Server")

                await server.start()

                await monitor.start()

            except BaseException:
                try:
                    if monitor is not None:
                        await monitor.stop()

                finally:
                    await server.stop(grace=0)

                logger.exception(
                    "grpc_server_start_failed",
                )

                raise

            self._server = server

            self._health_monitor = monitor

            self._bound_port = bound_port

            logger.info(
                "grpc_server_started",
                healthy=self.ready,
            )

    async def stop(self) -> None:
        """Корректно останавливает gRPC Server."""
        async with self._lifecycle_lock:
            if self._server is None:
                return

            server = self._server

            monitor = self._health_monitor

            logger.info("grpc_server_stopping")

            try:
                try:
                    if monitor is not None:
                        await monitor.stop()

                finally:
                    await server.stop(
                        grace=self._config.GRPC_SHUTDOWN_GRACE,
                    )

            finally:
                self._server = None

                self._health_monitor = None

                self._bound_port = None

            logger.info("grpc_server_stopped")

    async def wait_for_termination(self) -> None:
        """Ожидает завершения работающего gRPC Server."""
        await self.server.wait_for_termination()
