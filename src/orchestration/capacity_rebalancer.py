import asyncio

from src.application.services.capacity_rebalancer import (
    CapacityRebalancerService,
)
from src.observability import get_logger

logger = get_logger(__name__)


class CapacityRebalancerRuntime:
    """Периодически запускает перераспределение capacity."""

    def __init__(
        self,
        *,
        service: CapacityRebalancerService,
        interval_seconds: float = 5.0,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("Invalid rebalancer interval")

        self._service = service

        self._interval_seconds = interval_seconds

    async def run(
        self,
        stop_requested: asyncio.Event,
    ) -> None:
        """Выполняет циклы до получения сигнала остановки."""
        logger.info(
            "capacity_rebalancer_started",
        )

        try:
            while not stop_requested.is_set():
                try:
                    result = await self._service.execute()

                    if result is not None:
                        transfer = result.transfer

                        logger.info(
                            "capacity_rebalanced",
                            source_shard_id=(transfer.source_shard_id.value),
                            target_shard_id=(transfer.target_shard_id.value),
                            active_slots=transfer.active_slots,
                            pending_slots=transfer.pending_slots,
                            outstanding_slots=(transfer.outstanding_slots),
                        )

                except asyncio.CancelledError:
                    raise

                except Exception:
                    logger.exception(
                        "capacity_rebalance_failed",
                    )

                try:
                    await asyncio.wait_for(
                        stop_requested.wait(),
                        timeout=self._interval_seconds,
                    )

                except TimeoutError:
                    continue

        finally:
            logger.info(
                "capacity_rebalancer_stopped",
            )
