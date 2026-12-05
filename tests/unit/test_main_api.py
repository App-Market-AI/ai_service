import asyncio
import importlib
import signal
from contextlib import asynccontextmanager
from unittest.mock import Mock

import pytest


@pytest.mark.asyncio
async def test_api_shutdown_lifecycle(monkeypatch):
    """Проверяет однократное корректное завершение API."""
    main_api = importlib.import_module("src.main_api")

    lifecycle_events: list[str] = []

    callbacks = {}

    loop = asyncio.get_running_loop()

    def register_signal_handler(
        shutdown_signal,
        callback,
    ):
        """Сохраняет обработчик сигнала без изменения ОС."""
        callbacks[shutdown_signal] = callback

    remove_signal_handler = Mock(
        return_value=True,
    )

    monkeypatch.setattr(
        loop,
        "add_signal_handler",
        register_signal_handler,
    )

    monkeypatch.setattr(
        loop,
        "remove_signal_handler",
        remove_signal_handler,
    )

    grpc_server = Mock()
    grpc_server.ready = True

    @asynccontextmanager
    async def fake_lifespan():
        """Имитирует запуск и остановку инфраструктуры."""
        lifecycle_events.append("startup")

        try:
            # Имитируем получение SIGTERM.
            callbacks[signal.SIGTERM]()

            yield grpc_server

        finally:
            lifecycle_events.append("shutdown")

    logger = Mock()

    monkeypatch.setattr(
        main_api,
        "lifespan",
        fake_lifespan,
    )

    monkeypatch.setattr(
        main_api,
        "logger",
        logger,
    )

    await asyncio.wait_for(
        main_api.main(),
        timeout=1,
    )

    assert lifecycle_events == [
        "startup",
        "shutdown",
    ]

    event_names = [call.args[0] for call in logger.info.call_args_list]

    assert event_names == [
        "service_starting",
        "service_started",
        "service_stopping",
        "service_stopped",
    ]

    assert remove_signal_handler.call_count == 2
