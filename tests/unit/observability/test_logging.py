import json
import logging
import queue

import pytest

from src.observability import (
    clear_log_context,
    get_logger,
    logging_context,
    setup_logging,
    shutdown_logging,
)
from src.observability.logging import (
    SafeQueueHandler,
)


@pytest.fixture
def configured_logging(tmp_path):
    """Настраивает изолированное файловое логирование."""
    shutdown_logging()

    clear_log_context()

    setup_logging(
        level="DEBUG",
        service="ai-service",
        service_version="0.1.0",
        environment="testing",
        process_role="api",
        instance_id="test-instance",
        output="file",
        json_logs=True,
        log_dir=tmp_path,
        filename="test.log",
        queue_size=100,
        known_secrets=("test-private-key",),
    )

    yield tmp_path / "test.log"

    shutdown_logging()

    clear_log_context()


def read_events(path) -> list[dict]:
    """Читает JSON-события из тестового файла."""
    assert shutdown_logging(
        timeout=5,
    )

    return [
        json.loads(line)
        for line in path.read_text(
            encoding="utf-8",
        ).splitlines()
        if line.strip()
    ]


def test_json_logging(
    configured_logging,
) -> None:
    """Проверяет структуру JSON-события."""
    logger = get_logger("test.logger")

    logger.info(
        "research_started",
    )

    events = read_events(
        configured_logging,
    )

    event = next(item for item in events if item["event"] == "research_started")

    assert event["level"] == "info"

    assert event["service"] == "ai-service"

    assert event["environment"] == "testing"

    assert event["process_role"] == "api"

    assert event["instance_id"] == "test-instance"

    assert event["logger"] == "test.logger"

    assert "timestamp" in event


def test_context_in_json_logging(
    configured_logging,
) -> None:
    """Проверяет передачу контекста в JSON."""
    logger = get_logger("test.logger")

    with logging_context(
        request_id="request-1",
        correlation_id="correlation-1",
        tenant_id="125",
        user_id="408",
        run_id="run-1",
        worker_id="worker-1",
        attempt=1,
        fence=2,
    ):
        logger.info(
            "research_claimed",
        )

    events = read_events(
        configured_logging,
    )

    event = next(item for item in events if item["event"] == "research_claimed")

    assert event["request_id"] == "request-1"

    assert event["correlation_id"] == "correlation-1"

    assert event["tenant_id"] == "125"

    assert event["run_id"] == "run-1"

    assert event["worker_id"] == "worker-1"

    assert event["attempt"] == 1

    assert event["fence"] == 2


def test_secret_is_not_written_to_file(
    configured_logging,
) -> None:
    """Проверяет отсутствие секретов в итоговом файле."""
    logger = get_logger("test.logger")

    logger.info(
        "provider_request",
        api_key="test-private-key",
        password="postgres-password",
        query="private-user-question",
        model="test-private-key",
        payload={
            "secret": "nested-secret",
        },
    )

    assert shutdown_logging()

    content = configured_logging.read_text(
        encoding="utf-8",
    )

    assert "test-private-key" not in content

    assert "postgres-password" not in content

    assert "private-user-question" not in content

    assert "nested-secret" not in content


def test_exception_message_is_not_written(
    configured_logging,
) -> None:
    """Проверяет безопасное логирование исключений."""
    logger = get_logger("test.logger")

    try:
        raise RuntimeError(
            "secret-exception-message",
        )

    except RuntimeError:
        logger.exception(
            "research_failed",
        )

    events = read_events(
        configured_logging,
    )

    event = next(item for item in events if item["event"] == "research_failed")

    assert event["error_type"] == "RuntimeError"

    assert "secret-exception-message" not in str(
        event,
    )


def test_stdlib_logging_context(
    configured_logging,
) -> None:
    """Проверяет обработку логов стандартного logging."""
    logger = logging.getLogger(
        "external.library",
    )

    with logging_context(
        tenant_id="125",
        run_id="run-1",
    ):
        logger.warning(
            "Private external message",
        )

    events = read_events(
        configured_logging,
    )

    event = next(item for item in events if item.get("logger") == "external.library")

    assert event["event"] == "stdlib_log"

    assert event["tenant_id"] == "125"

    assert event["run_id"] == "run-1"

    assert "Private external message" not in str(
        event,
    )


def test_metadata_cannot_be_overridden(
    configured_logging,
) -> None:
    """Проверяет приоритет доверенных метаданных."""
    logger = get_logger("test.logger")

    logger.info(
        "research_started",
        service="fake-service",
        environment="fake-environment",
        process_role="fake-role",
    )

    events = read_events(
        configured_logging,
    )

    event = next(item for item in events if item["event"] == "research_started")

    assert event["service"] == "ai-service"

    assert event["environment"] == "testing"

    assert event["process_role"] == "api"


def test_queue_overflow() -> None:
    """Проверяет неблокирующее поведение переполненной очереди."""
    log_queue = queue.Queue(
        maxsize=1,
    )

    handler = SafeQueueHandler(
        log_queue,
    )

    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="",
        lineno=0,
        msg="test",
        args=(),
        exc_info=None,
    )

    handler.enqueue(record)

    handler.enqueue(record)

    assert log_queue.qsize() == 1

    assert handler.dropped == 1


def test_queue_rejects_records_after_stop() -> None:
    """Проверяет прекращение приёма записей."""
    log_queue = queue.Queue(
        maxsize=10,
    )

    handler = SafeQueueHandler(
        log_queue,
    )

    handler.stop_accepting()

    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="",
        lineno=0,
        msg="test",
        args=(),
        exc_info=None,
    )

    handler.enqueue(record)

    assert log_queue.empty()

    assert handler.dropped == 1


def test_shutdown_flushes_pending_logs(
    configured_logging,
) -> None:
    """Проверяет сохранение записей перед остановкой."""
    logger = get_logger("test.logger")

    for number in range(20):
        logger.info(
            "test_event",
            count=number,
        )

    events = read_events(
        configured_logging,
    )

    test_events = [event for event in events if event["event"] == "test_event"]

    assert len(test_events) == 20

    assert [event["count"] for event in test_events] == list(range(20))


def test_shutdown_is_idempotent(
    configured_logging,
) -> None:
    """Проверяет повторную остановку логирования."""
    assert shutdown_logging()

    assert shutdown_logging()


def test_setup_is_idempotent(
    configured_logging,
) -> None:
    """Проверяет отсутствие повторной инициализации runtime."""
    root = logging.getLogger()

    initial_handlers = tuple(
        root.handlers,
    )

    setup_logging(
        output="stdout",
    )

    assert (
        tuple(
            root.handlers,
        )
        == initial_handlers
    )


def test_stdlib_exception_does_not_leak_secrets(
    configured_logging,
) -> None:
    """Проверяет безопасную обработку стандартных логов исключений."""
    logger = logging.getLogger("external.library")

    with logging_context(
        tenant_id="125",
        run_id="run-1",
    ):
        try:
            raise RuntimeError(
                "private-database-password",
            )

        except RuntimeError:
            logger.exception(
                "Private exception message",
            )

    events = read_events(configured_logging)

    event = next(item for item in events if item.get("logger") == "external.library")

    assert event["event"] == "stdlib_log"
    assert event["error_type"] == "RuntimeError"
    assert event["tenant_id"] == "125"
    assert event["run_id"] == "run-1"

    assert "_record" not in event
    assert "_from_structlog" not in event
    assert "exc_info" not in event
    assert "private-database-password" not in str(event)
    assert "Private exception message" not in str(event)
