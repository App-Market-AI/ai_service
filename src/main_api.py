import asyncio
import signal

from src.core.lifespan import lifespan
from src.observability.logging import init_logging, shutdown_logging


async def main() -> None:
    """Запускает gRPC API и ожидает сигнал остановки."""
    loop = asyncio.get_running_loop()
    stop_requested = asyncio.Event()
    shutdown_signals = (signal.SIGINT, signal.SIGTERM)

    for shutdown_signal in shutdown_signals:
        loop.add_signal_handler(shutdown_signal, stop_requested.set)

    try:
        async with lifespan():
            await stop_requested.wait()
    finally:
        for shutdown_signal in shutdown_signals:
            loop.remove_signal_handler(shutdown_signal)


if __name__ == "__main__":
    init_logging()
    try:
        asyncio.run(main())
    finally:
        shutdown_logging()
