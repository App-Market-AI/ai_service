import asyncio
import signal

from src.core import settings
from src.core.maintenance_services import (
    create_maintenance_runtime,
)
from src.core.postgres_runtime import (
    build_postgres_runtime_pool,
)
from src.core.settings.enums import ProcessRole
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from src.observability import (
    get_logger,
    init_logging,
    shutdown_logging,
)

logger = get_logger(__name__)


async def main() -> None:
    """Запускает отдельный процесс обслуживания исследований."""
    if settings.APP_ROLE != ProcessRole.SWEEPER:
        raise ValueError(
            "Sweeper requires APP_ROLE=sweeper",
        )

    postgres = build_postgres_runtime_pool(
        settings,
        role=PostgresRuntimeRole.MAINTENANCE,
    )

    try:
        await postgres.start()

        runtime = create_maintenance_runtime(
            postgres,
            settings,
        )

        loop = asyncio.get_running_loop()

        stop_requested = asyncio.Event()

        shutdown_signals = (
            signal.SIGINT,
            signal.SIGTERM,
        )

        for shutdown_signal in shutdown_signals:
            loop.add_signal_handler(
                shutdown_signal,
                stop_requested.set,
            )

        logger.info(
            "sweeper_service_started",
            batch_size=settings.SWEEPER_BATCH_SIZE,
            interval_seconds=settings.SWEEPER_INTERVAL_SECONDS,
        )

        runtime_task = asyncio.create_task(
            runtime.run(),
            name="maintenance-runtime",
        )

        stop_task = asyncio.create_task(
            stop_requested.wait(),
            name="maintenance-stop",
        )

        try:
            completed, _ = await asyncio.wait(
                {runtime_task, stop_task},
                return_when=asyncio.FIRST_COMPLETED,
            )

            if runtime_task in completed:
                await runtime_task

                return

            runtime.request_stop()

            try:
                async with asyncio.timeout(
                    settings.SWEEPER_SHUTDOWN_GRACE_SECONDS,
                ):
                    await asyncio.shield(runtime_task)

            except TimeoutError:
                logger.warning(
                    "sweeper_shutdown_timeout",
                )

                runtime_task.cancel()

                await asyncio.gather(
                    runtime_task,
                    return_exceptions=True,
                )

        finally:
            runtime.request_stop()

            stop_task.cancel()

            if not runtime_task.done():
                runtime_task.cancel()

            await asyncio.gather(
                runtime_task,
                stop_task,
                return_exceptions=True,
            )

            for shutdown_signal in shutdown_signals:
                loop.remove_signal_handler(
                    shutdown_signal,
                )

    finally:
        await postgres.stop()

        logger.info(
            "sweeper_service_stopped",
        )


if __name__ == "__main__":
    init_logging()

    exit_code = 0

    try:
        asyncio.run(main())

    except Exception:
        logger.exception(
            "sweeper_service_failed",
        )

        exit_code = 1

    finally:
        shutdown_logging(
            timeout=settings.LOG_SHUTDOWN_TIMEOUT_SECONDS,
        )

    raise SystemExit(exit_code)
