import asyncio
from dataclasses import FrozenInstanceError
from uuid import uuid4

import pytest
from ai.v1 import ai_service_pb2

from src.domain.research.identity import (
    InvalidIdentityError,
    ResearchIdentity,
)
from src.observability import get_log_context
from src.presentation.grpc.interceptors.context import (
    RequestContext,
    RequestContextNotFoundError,
    bind_request_context,
    build_request_context,
    get_request_context,
)


@pytest.fixture
def request_context() -> RequestContext:
    """Создаёт тестовый Request Context."""
    return RequestContext(
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
        rpc_method="/ai.v1.AIService/StartResearch",
        request_id=uuid4(),
    )


def test_context_unavailable() -> None:
    """Проверяет получение отсутствующего контекста."""
    with pytest.raises(RequestContextNotFoundError):
        get_request_context()


def test_bind_context(
    request_context: RequestContext,
) -> None:
    """Проверяет установку контекста."""
    with bind_request_context(request_context):
        current = get_request_context()

        assert current is request_context

        assert current.tenant_id == 125

        assert current.user_id == 408


def test_context_reset(
    request_context: RequestContext,
) -> None:
    """Проверяет восстановление контекста после выхода."""
    with bind_request_context(request_context):
        assert get_request_context() is request_context

    with pytest.raises(RequestContextNotFoundError):
        get_request_context()


def test_context_reset_after_exception(
    request_context: RequestContext,
) -> None:
    """Проверяет очистку контекста при исключении."""
    with (
        pytest.raises(RuntimeError),
        bind_request_context(request_context),
    ):
        raise RuntimeError("Test application error")

    with pytest.raises(RequestContextNotFoundError):
        get_request_context()


def test_nested_context(
    request_context: RequestContext,
) -> None:
    """Проверяет восстановление вложенного контекста."""
    second_context = RequestContext(
        identity=ResearchIdentity(
            tenant_id=300,
            user_id=800,
        ),
        rpc_method="/ai.v1.AIService/GetRun",
        run_id=uuid4(),
    )

    with bind_request_context(request_context):
        assert get_request_context().tenant_id == 125

        with bind_request_context(second_context):
            assert get_request_context().tenant_id == 300

        assert get_request_context().tenant_id == 125


def test_logging_context(
    request_context: RequestContext,
) -> None:
    """Проверяет передачу identity в структурированные логи."""
    with bind_request_context(request_context):
        log_context = get_log_context()

        assert log_context["tenant_id"] == 125

        assert log_context["user_id"] == 408

        assert log_context["request_id"] == str(request_context.request_id)


def test_context_is_immutable(
    request_context: RequestContext,
) -> None:
    """Проверяет неизменяемость Request Context."""
    with pytest.raises(FrozenInstanceError):
        request_context.rpc_method = "invalid"


@pytest.mark.asyncio
async def test_concurrent_context_isolation() -> None:
    """Проверяет изоляцию конкурентных asyncio tasks."""

    async def execute(
        tenant_id: int,
    ) -> int:
        context = RequestContext(
            identity=ResearchIdentity(
                tenant_id=tenant_id,
                user_id=tenant_id + 100,
            ),
            rpc_method="/ai.v1.AIService/GetRun",
            run_id=uuid4(),
        )

        with bind_request_context(context):
            await asyncio.sleep(0.01)

            return get_request_context().tenant_id

    results = await asyncio.gather(*(execute(index) for index in range(1, 51)))

    assert results == list(range(1, 51))


@pytest.mark.asyncio
async def test_context_reset_after_cancellation(
    request_context: RequestContext,
) -> None:
    """Проверяет очистку контекста внутри отменённой задачи."""
    started = asyncio.Event()

    async def execute() -> None:
        try:
            with bind_request_context(request_context):
                started.set()

                await asyncio.sleep(60)

        finally:
            with pytest.raises(RequestContextNotFoundError):
                get_request_context()

    task = asyncio.create_task(execute())

    await asyncio.wait_for(
        started.wait(),
        timeout=1,
    )

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


def test_build_start_research_context() -> None:
    """Проверяет создание контекста StartResearch."""
    request_id = uuid4()

    request = ai_service_pb2.StartResearchRequest(
        request_id=str(request_id),
        query="Analyze Spotify",
        tenant_id="125",
        user_id="408",
    )

    context = build_request_context(
        request=request,
        rpc_method="/ai.v1.AIService/StartResearch",
    )

    assert context.request_id == request_id

    assert context.run_id is None

    assert context.tenant_id == 125

    assert context.user_id == 408


@pytest.mark.parametrize(
    "message_class",
    [
        ai_service_pb2.GetRunRequest,
        ai_service_pb2.CancelRunRequest,
        ai_service_pb2.WatchRunRequest,
    ],
)
def test_build_existing_run_context(
    message_class,
) -> None:
    """Проверяет создание контекста для существующего Run."""
    run_id = uuid4()

    request = message_class(
        run_id=str(run_id),
        tenant_id="125",
        user_id="408",
    )

    context = build_request_context(
        request=request,
        rpc_method="test.rpc",
    )

    assert context.run_id == run_id

    assert context.request_id is None

    assert context.tenant_id == 125


def test_build_context_invalid_identity() -> None:
    """Проверяет отклонение некорректной identity."""
    request = ai_service_pb2.StartResearchRequest(
        request_id=str(uuid4()),
        tenant_id="invalid",
        user_id="408",
    )

    with pytest.raises(InvalidIdentityError):
        build_request_context(
            request=request,
            rpc_method="/ai.v1.AIService/StartResearch",
        )


def test_build_context_invalid_request_type() -> None:
    """Проверяет отклонение неизвестного типа запроса."""
    with pytest.raises(InvalidIdentityError):
        build_request_context(
            request=object(),
            rpc_method="/ai.v1.AIService/Unknown",
        )
