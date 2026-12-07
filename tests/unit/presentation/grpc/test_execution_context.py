import asyncio

import pytest

from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import UnauthenticatedError
from src.domain.security.identity import ServiceIdentity
from src.presentation.grpc.interceptors.execution_context import (
    ExecutionRequestContext,
    bind_execution_request_context,
    get_execution_request_context,
)


def build_context(
    worker_id: str = "worker-test",
) -> ExecutionRequestContext:
    """Создаёт доверенный тестовый контекст Worker."""
    identity = ServiceIdentity(
        service_kind=ServiceKind.AI_WORKER,
        subject=worker_id,
    )

    security_context = SecurityContext.for_worker(
        service=identity,
        worker_id=worker_id,
    )

    return ExecutionRequestContext(
        worker_id=worker_id,
        rpc_method=("/ai.v1.AIExecutionService/ClaimResearch"),
        security_context=security_context,
    )


def test_execution_context_is_required():
    """Запрещает получение отсутствующего контекста."""
    with pytest.raises(UnauthenticatedError):
        get_execution_request_context()


def test_bind_execution_context():
    """Устанавливает контекст на время выполнения операции."""
    context = build_context()

    with bind_execution_request_context(context):
        assert get_execution_request_context() is context

    with pytest.raises(UnauthenticatedError):
        get_execution_request_context()


def test_execution_context_restores_previous_value():
    """Восстанавливает предыдущий вложенный контекст."""
    first = build_context("worker-first")

    second = build_context("worker-second")

    with bind_execution_request_context(first):
        assert get_execution_request_context() is first

        with bind_execution_request_context(second):
            assert get_execution_request_context() is second

        assert get_execution_request_context() is first


def test_execution_context_resets_on_error():
    """Очищает контекст после исключения."""
    context = build_context()

    with pytest.raises(RuntimeError), bind_execution_request_context(context):
        raise RuntimeError("Test error")

    with pytest.raises(UnauthenticatedError):
        get_execution_request_context()


@pytest.mark.asyncio
async def test_execution_context_isolated_between_tasks():
    """Изолирует контексты конкурентных Worker RPC."""

    async def execute(worker_id: str) -> str:
        context = build_context(worker_id)

        with bind_execution_request_context(context):
            await asyncio.sleep(0)

            return get_execution_request_context().worker_id

    results = await asyncio.gather(
        *(execute(f"worker-{index}") for index in range(20)),
    )

    assert results == [f"worker-{index}" for index in range(20)]


@pytest.mark.asyncio
async def test_execution_context_resets_on_cancellation():
    """Восстанавливает контекст после отмены задачи."""
    context = build_context()

    started = asyncio.Event()

    never_completed = asyncio.Event()

    async def execute():
        try:
            with bind_execution_request_context(context):
                started.set()

                await never_completed.wait()

        finally:
            with pytest.raises(UnauthenticatedError):
                get_execution_request_context()

    task = asyncio.create_task(execute())

    await started.wait()

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
