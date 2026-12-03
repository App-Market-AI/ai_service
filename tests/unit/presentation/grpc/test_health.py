import asyncio
from unittest.mock import AsyncMock

import pytest
from grpc_health.v1 import health

from src.presentation.grpc.health import (
    GrpcHealthMonitor,
)


@pytest.fixture
def health_servicer():
    """Создаёт тестовый gRPC Health Servicer."""
    return AsyncMock(
        spec=health.aio.HealthServicer,
    )


@pytest.fixture
def probe():
    """Создаёт тестовую проверку инфраструктуры."""
    return AsyncMock(
        return_value=True,
    )


@pytest.fixture
def monitor(health_servicer, probe):
    """Создаёт Health Monitor для unit-тестов."""
    return GrpcHealthMonitor(
        health_servicer=health_servicer,
        service_name="ai.v1.AIService",
        readiness_probe=probe,
        interval=0.05,
        timeout=0.1,
    )


@pytest.mark.asyncio
async def test_initial_readiness(monitor):
    """Проверяет начальное состояние readiness."""
    await monitor.initialize()

    assert monitor.ready is False


@pytest.mark.asyncio
async def test_successful_probe(monitor, probe):
    """Проверяет готовность при доступной инфраструктуре."""
    assert await monitor.check_once()

    assert monitor.ready is True

    probe.assert_awaited_once()


@pytest.mark.asyncio
async def test_failed_probe(monitor, probe):
    """Проверяет изменение readiness при отказе PostgreSQL."""
    await monitor.check_once()

    assert monitor.ready

    probe.return_value = False

    assert await monitor.check_once() is False

    assert not monitor.ready


@pytest.mark.asyncio
async def test_probe_exception(monitor, probe):
    """Проверяет обработку ошибки инфраструктуры."""
    await monitor.check_once()

    probe.side_effect = OSError("Connection failed")

    assert await monitor.check_once() is False

    assert not monitor.ready


@pytest.mark.asyncio
async def test_probe_timeout(monitor, probe):
    """Проверяет ограничение времени health probe."""

    async def slow_probe():
        await asyncio.sleep(10)

        return True

    probe.side_effect = slow_probe

    assert await monitor.check_once() is False

    assert not monitor.ready


@pytest.mark.asyncio
async def test_readiness_recovery(monitor, probe):
    """Проверяет автоматическое восстановление readiness."""
    probe.return_value = False

    await monitor.check_once()

    assert not monitor.ready

    probe.return_value = True

    await monitor.check_once()

    assert monitor.ready


@pytest.mark.asyncio
async def test_failure_threshold(
    health_servicer,
    probe,
):
    """Проверяет последовательность неуспешных проверок."""
    monitor = GrpcHealthMonitor(
        health_servicer=health_servicer,
        service_name="ai.v1.AIService",
        readiness_probe=probe,
        failure_threshold=2,
    )

    await monitor.check_once()

    assert monitor.ready

    probe.return_value = False

    await monitor.check_once()

    assert monitor.ready

    await monitor.check_once()

    assert not monitor.ready


@pytest.mark.asyncio
async def test_success_threshold(
    health_servicer,
    probe,
):
    """Проверяет последовательность успешных проверок."""
    monitor = GrpcHealthMonitor(
        health_servicer=health_servicer,
        service_name="ai.v1.AIService",
        readiness_probe=probe,
        success_threshold=2,
    )

    await monitor.check_once()

    assert not monitor.ready

    await monitor.check_once()

    assert monitor.ready


@pytest.mark.asyncio
async def test_monitor_start_stop(
    monitor,
    health_servicer,
):
    """Проверяет остановку фоновой задачи."""
    await monitor.start()

    assert monitor.ready

    await monitor.stop()

    assert not monitor.ready

    health_servicer.enter_graceful_shutdown.assert_awaited_once()


@pytest.mark.asyncio
async def test_background_monitoring(monitor, probe):
    """Проверяет периодическое обновление readiness."""
    await monitor.start()

    try:
        assert monitor.ready

        probe.return_value = False

        async with asyncio.timeout(1):
            while monitor.ready:
                await asyncio.sleep(0.01)

        probe.return_value = True

        async with asyncio.timeout(1):
            while not monitor.ready:
                await asyncio.sleep(0.01)

    finally:
        await monitor.stop()
