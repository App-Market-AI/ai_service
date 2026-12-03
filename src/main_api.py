import asyncio
import signal

from src.core import settings
from src.core.lifespan import lifespan
from src.observability import (
    get_logger,
    init_logging,
    shutdown_logging,
)

logger = get_logger(__name__)


async def main() -> None:
    """Запускает gRPC API и ожидает сигнал остановки."""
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
        "service_starting",
    )

    try:
        async with lifespan() as grpc_server:
            logger.info(
                "service_started",
                healthy=grpc_server.ready,
            )

            await stop_requested.wait()

            logger.info(
                "service_stopping",
            )

            await stop_requested.wait()

            logger.info(
                "service_stopping",
            )

        logger.info(
            "service_stopped",
        )

    except asyncio.CancelledError:
        logger.warning(
            "service_cancelled",
        )

        raise

    except Exception:
        logger.exception(
            "service_failed",
        )

        raise

    finally:
        for shutdown_signal in shutdown_signals:
            loop.remove_signal_handler(
                shutdown_signal,
            )


if __name__ == "__main__":
    init_logging()

    exit_code = 0

    try:
        asyncio.run(main())

    except Exception:  # noqa: BLE001
        exit_code = 1

    finally:
        shutdown_logging(
            timeout=settings.LOG_SHUTDOWN_TIMEOUT_SECONDS,
        )

    raise SystemExit(exit_code)
