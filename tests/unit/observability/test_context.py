import asyncio
from uuid import UUID

import pytest

from src.observability.context import (
    bind_log_context,
    clear_log_context,
    generate_correlation_id,
    get_log_context,
    logging_context,
)


@pytest.fixture(autouse=True)
def clean_log_context():
    """Очищает контекст до и после каждого теста."""
    clear_log_context()

    yield

    clear_log_context()


def test_bind_log_context() -> None:
    """Проверяет добавление контекста."""
    bind_log_context(
        tenant_id="125",
        run_id="run-1",
    )

    assert get_log_context() == {
        "tenant_id": "125",
        "run_id": "run-1",
    }


def test_clear_log_context() -> None:
    """Проверяет очистку контекста."""
    bind_log_context(
        run_id="run-1",
    )

    clear_log_context()

    assert get_log_context() == {}


def test_context_ignores_sensitive_fields() -> None:
    """Проверяет исключение неразрешённых полей."""
    bind_log_context(
        run_id="run-1",
        password="secret",
        query="private query",
    )

    assert get_log_context() == {
        "run_id": "run-1",
    }


def test_context_ignores_none() -> None:
    """Проверяет отсутствие пустых полей контекста."""
    bind_log_context(
        run_id=None,
        tenant_id="125",
    )

    assert get_log_context() == {
        "tenant_id": "125",
    }


def test_logging_context_restores_previous_values() -> None:
    """Проверяет восстановление исходного контекста."""
    bind_log_context(
        tenant_id="125",
    )

    with logging_context(
        tenant_id="126",
        run_id="run-1",
    ):
        assert get_log_context() == {
            "tenant_id": "126",
            "run_id": "run-1",
        }

    assert get_log_context() == {
        "tenant_id": "125",
    }


def test_nested_logging_context() -> None:
    """Проверяет вложенные контексты логирования."""
    with logging_context(
        run_id="run-1",
    ):
        with logging_context(
            node="triage",
        ):
            assert get_log_context() == {
                "run_id": "run-1",
                "node": "triage",
            }

        assert get_log_context() == {
            "run_id": "run-1",
        }

    assert get_log_context() == {}


def test_context_restored_after_exception() -> None:
    """Проверяет очистку контекста при исключении."""
    with (
        pytest.raises(RuntimeError),
        logging_context(
            run_id="run-1",
        ),
    ):
        raise RuntimeError("test error")

    assert get_log_context() == {}


@pytest.mark.asyncio
async def test_concurrent_task_context_isolation() -> None:
    """Проверяет изоляцию контекста асинхронных исследований."""

    async def execute(
        tenant_id: str,
        run_id: str,
    ) -> dict:
        with logging_context(
            tenant_id=tenant_id,
            run_id=run_id,
        ):
            await asyncio.sleep(0)

            return get_log_context()

    first, second = await asyncio.gather(
        execute("125", "run-1"),
        execute("126", "run-2"),
    )

    assert first == {
        "tenant_id": "125",
        "run_id": "run-1",
    }

    assert second == {
        "tenant_id": "126",
        "run_id": "run-2",
    }

    assert get_log_context() == {}


@pytest.mark.asyncio
async def test_context_restored_after_cancellation() -> None:
    """Проверяет восстановление контекста при отмене задачи."""
    started = asyncio.Event()

    async def execute() -> None:
        with logging_context(
            run_id="run-1",
        ):
            started.set()

            await asyncio.sleep(3600)

    task = asyncio.create_task(execute())

    await started.wait()

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert get_log_context() == {}


def test_generate_correlation_id() -> None:
    """Проверяет генерацию уникального идентификатора."""
    first = generate_correlation_id()

    second = generate_correlation_id()

    assert UUID(first).version == 4

    assert first != second
