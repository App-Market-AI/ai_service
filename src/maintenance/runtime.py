import asyncio
import math

import structlog

from src.application.use_cases.sweep_research import (
    SweepResearchUseCase,
)


class MaintenanceRuntime:
    """Управляет периодическим обслуживанием исследований."""

    def __init__(
        self,
        *,
        use_case: SweepResearchUseCase,
        batch_size: int = 100,
        polling_interval_seconds: float = 1.0,
        error_delay_seconds: float = 5.0,
        batch_timeout_seconds: float = 30.0,
    ) -> None:
        if type(batch_size) is not int or not 1 <= batch_size <= 1000:
            raise ValueError("Invalid batch size")

        for value in (
            polling_interval_seconds,
            error_delay_seconds,
            batch_timeout_seconds,
        ):
            if not math.isfinite(value) or value <= 0:
                raise ValueError("Invalid maintenance interval")

        self._use_case = use_case

        self._batch_size = batch_size

        self._polling_interval_seconds = polling_interval_seconds

        self._error_delay_seconds = error_delay_seconds

        self._batch_timeout_seconds = batch_timeout_seconds

        self._stop_event = asyncio.Event()

        self._running = False

        self._logger = structlog.get_logger(
            __name__,
        )

    @property
    def running(self) -> bool:
        """Возвращает состояние фонового цикла."""
        return self._running

    def request_stop(self) -> None:
        """Запрашивает штатное завершение Sweeper."""
        self._stop_event.set()

    async def _wait(
        self,
        delay_seconds: float,
    ) -> None:
        """Ожидает следующего прохода или сигнала остановки."""
        try:
            async with asyncio.timeout(delay_seconds):
                await self._stop_event.wait()

        except TimeoutError:
            pass

    async def run(self) -> None:
        """Выполняет обслуживание до получения сигнала остановки."""
        if self._running:
            raise RuntimeError(
                "Maintenance Runtime is already running",
            )

        self._running = True

        self._logger.info(
            "maintenance_runtime_started",
            batch_size=self._batch_size,
        )

        try:
            while not self._stop_event.is_set():
                delay = self._polling_interval_seconds

                try:
                    async with asyncio.timeout(
                        self._batch_timeout_seconds,
                    ):
                        result = await self._use_case.execute(
                            batch_size=self._batch_size,
                        )

                    if result.scanned:
                        self._logger.info(
                            "maintenance_batch_completed",
                            scanned=result.scanned,
                            finalized=result.finalized,
                            cancelled=result.cancelled,
                            deadline_exceeded=(result.deadline_exceeded),
                            worker_lost=result.worker_lost,
                            accounting_pending=(result.accounting_pending),
                            skipped=result.skipped,
                        )

                except TimeoutError:
                    delay = self._error_delay_seconds

                    self._logger.warning(
                        "maintenance_batch_timeout",
                    )

                except Exception:
                    delay = self._error_delay_seconds

                    self._logger.exception(
                        "maintenance_batch_failed",
                    )

                await self._wait(delay)

        finally:
            self._running = False

            self._logger.info(
                "maintenance_runtime_stopped",
            )
