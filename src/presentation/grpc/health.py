import asyncio
from collections.abc import Awaitable, Callable

from grpc_health.v1 import health, health_pb2

from src.observability import get_logger

logger = get_logger(__name__)


LIVENESS_SERVICE = "liveness"

READINESS_SERVICE = "readiness"

ROOT_SERVICE = ""


SERVING = health_pb2.HealthCheckResponse.SERVING

NOT_SERVING = health_pb2.HealthCheckResponse.NOT_SERVING


ReadinessProbe = Callable[[], Awaitable[bool]]


class GrpcHealthMonitor:
    """Управляет liveness и динамической readiness gRPC-сервера."""

    def __init__(
        self,
        *,
        health_servicer: health.aio.HealthServicer,
        service_name: str,
        readiness_probe: ReadinessProbe,
        interval: float = 5.0,
        timeout: float = 2.0,
        failure_threshold: int = 1,
        success_threshold: int = 1,
        additional_service_names: tuple[str, ...] = (),
    ) -> None:
        if interval <= 0 or timeout <= 0:
            raise ValueError("Health interval and timeout must be positive")

        if failure_threshold < 1 or success_threshold < 1:
            raise ValueError("Health thresholds must be positive")

        self._health_servicer = health_servicer
        self._service_name = service_name
        self._additional_service_names = additional_service_names
        self._readiness_probe = readiness_probe

        self._interval = interval
        self._timeout = timeout

        self._failure_threshold = failure_threshold
        self._success_threshold = success_threshold

        self._failure_count = 0
        self._success_count = 0

        self._ready = False

        self._task: asyncio.Task[None] | None = None

    @property
    def ready(self) -> bool:
        """Возвращает последнее опубликованное состояние readiness."""
        return self._ready

    async def initialize(self) -> None:
        """Регистрирует начальное состояние health-сервисов."""
        await self._health_servicer.set(
            LIVENESS_SERVICE,
            NOT_SERVING,
        )

        await self._publish_readiness(
            False,
            force=True,
        )

    async def _publish_readiness(
        self,
        ready: bool,
        *,
        force: bool = False,
    ) -> None:
        """Публикует состояние готовности API."""
        if self._ready == ready and not force:
            return

        status = SERVING if ready else NOT_SERVING

        for service_name in (
            ROOT_SERVICE,
            READINESS_SERVICE,
            self._service_name,
            *self._additional_service_names,
        ):
            await self._health_servicer.set(
                service_name,
                status,
            )

        self._ready = ready

        logger.info(
            "grpc_readiness_changed",
            healthy=ready,
        )

    async def check_once(self) -> bool:
        """Выполняет одну ограниченную проверку зависимостей."""
        try:
            async with asyncio.timeout(self._timeout):
                healthy = await self._readiness_probe()

        except Exception:  # noqa: BLE001
            healthy = False

            logger.warning(
                "grpc_readiness_probe_failed",
                healthy=False,
            )

        if healthy:
            self._success_count = min(
                self._success_count + 1,
                self._success_threshold,
            )

            self._failure_count = 0

            if self._success_count >= self._success_threshold:
                await self._publish_readiness(True)

        else:
            self._failure_count = min(
                self._failure_count + 1,
                self._failure_threshold,
            )

            self._success_count = 0

            if self._failure_count >= self._failure_threshold:
                await self._publish_readiness(False)

        return healthy

    async def _run(self) -> None:
        """Периодически обновляет состояние зависимостей."""
        try:
            while True:
                await asyncio.sleep(self._interval)

                await self.check_once()

        except asyncio.CancelledError:
            raise

        except Exception:
            logger.exception(
                "grpc_health_monitor_failed",
            )

            await self._publish_readiness(
                False,
                force=True,
            )

    async def start(self) -> None:
        """Запускает фоновую проверку readiness."""
        if self._task is not None:
            return

        await self._health_servicer.set(
            LIVENESS_SERVICE,
            SERVING,
        )

        await self.check_once()

        self._task = asyncio.create_task(
            self._run(),
            name="grpc-health-monitor",
        )

    async def stop(self) -> None:
        """Останавливает мониторинг и переводит API в NOT_SERVING."""
        task = self._task

        self._task = None

        try:
            if task is not None:
                task.cancel()

                results = await asyncio.gather(
                    task,
                    return_exceptions=True,
                )

                result = results[0]

                if isinstance(result, Exception):
                    logger.warning(
                        "grpc_health_monitor_stop_failed",
                        error_type=type(result).__name__,
                    )

        finally:
            self._ready = False

            await self._health_servicer.enter_graceful_shutdown()
