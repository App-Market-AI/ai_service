from ai.v1 import (
    ai_service_pb2,
    ai_service_pb2_grpc,
)
from grpc_health.v1 import (
    health,
    health_pb2,
    health_pb2_grpc,
)

import grpc
from src.core import settings
from src.observability import logger
from src.presentation.grpc.interceptors.unary import (
    UnaryUnaryInterceptor,
)
from src.presentation.grpc.servicers import AIService


class GrpcServer:
    """
    Asynchronous gRPC server with health checks and reflection support
    """

    def __init__(
        self,
        ai_service: AIService,
        *,
        enable_logging_interceptor: bool = True,
    ):
        self._ai_service = ai_service
        self._server: grpc.aio.Server | None = None
        self._health_servicer: health.aio.HealthServicer | None = None
        self._interceptor = (
            UnaryUnaryInterceptor() if enable_logging_interceptor else None
        )

    @property
    def server(self) -> grpc.aio.Server | None:
        """
        Get the server instance.

        :return: Server instance if initialized, raises RuntimeError otherwise
        :raises RuntimeError: If server is not initialized
        """
        if self._server is None:
            raise RuntimeError("gRPC Server is not initialized")
        return self._server

    def get_interceptor(self) -> UnaryUnaryInterceptor | None:
        """
        Получить интерсептор логирования.

        :return: Экземпляр интерсептора или None если не активен
        """
        return self._interceptor

    async def start(self) -> None:
        """
        Инициализация и запуск gRPC сервера

        :raises Exception: If server fails to start
        """
        if self._server is not None:
            await logger.ainfo("gRPC Server already started")
            return

        server = grpc.aio.server(
            maximum_concurrent_rpcs=settings.GRPC_MAX_CONCURRENT_RPCS,
            interceptors=()
            if not self._interceptor
            else (self._interceptor.intercept_service,),
            options=[
                ("grpc.max_send_message_length", settings.GRPC_MAX_SEND_MESSAGE_LENGTH),
                (
                    "grpc.max_receive_message_length",
                    settings.GRPC_MAX_RECEIVE_MESSAGE_LENGTH,
                ),
                ("grpc.so_reuseport", 0),
            ],
        )

        try:
            # Register AI Service
            ai_service_pb2_grpc.add_AIServiceServicer_to_server(
                self._ai_service,
                server,
            )

            # Create and register Health Servicer
            health_servicer = health.aio.HealthServicer()
            health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)

            # Register AI service for health checks
            ai_service_name = ai_service_pb2.DESCRIPTOR.services_by_name[
                "AIService"
            ].full_name
            await health_servicer.set(
                ai_service_name, health_pb2.HealthCheckResponse.SERVING
            )

            # Set root path as serving
            await health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)

            # Enable reflection if enabled in settings
            if settings.GRPC_REFLECTION_ENABLED:
                from grpc_reflection.v1alpha import reflection

                service_names = (
                    ai_service_name,
                    health_pb2.DESCRIPTOR.services_by_name["Health"].full_name,
                    reflection.SERVICE_NAME,
                )
                reflection.enable_server_reflection(service_names, server)

            # Bind address and start server
            address = f"{settings.GRPC_HOST}:{settings.GRPC_PORT}"
            server.add_insecure_port(address)

            await server.start()

        except BaseException:
            await logger.aerror("Failed to start gRPC server", exc_info=True)
            await server.stop(0)
            raise

        self._server = server
        self._health_servicer = health_servicer

        await logger.ainfo(
            "grpc_server_started",
            address=address,
            reflection=settings.GRPC_REFLECTION_ENABLED,
            max_concurrent_rpcs=settings.GRPC_MAX_CONCURRENT_RPCS,
            interceptor_enabled=self._interceptor is not None,
        )

    async def stop(self) -> None:
        """
        Остановка gRPC Server с grace shutdown

        :raises Exception: If server fails to stop properly
        """
        if self._server is None:
            await logger.awarning("Cannot stop gRPC server: not initialized")
            return

        server = self._server
        health_servicer = self._health_servicer

        # Clear references before stopping
        self._server = None
        self._health_servicer = None

        try:
            await logger.ainfo(
                "grpc_server_stopping",
                grace_seconds=settings.GRPC_SHUTDOWN_GRACE,
            )
            if health_servicer is not None:
                await health_servicer.enter_graceful_shutdown()
        finally:
            # Stop the server with grace period
            await server.stop(grace=settings.GRPC_SHUTDOWN_GRACE)

        await logger.ainfo("grpc_server_stopped")

    async def wait_for_termination(self) -> None:
        """
        Ожидание завершения gRPC Server

        :raises Exception: If server terminates with error
        """
        if self._server is None:
            await logger.awarning("Cannot wait for termination: server not initialized")
            return

        await self._server.wait_for_termination()
