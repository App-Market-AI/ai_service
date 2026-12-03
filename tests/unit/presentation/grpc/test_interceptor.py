from uuid import UUID, uuid4

import pytest

from src.presentation.grpc.interceptors import (
    extract_correlation_id,
)


def test_valid_correlation_id() -> None:
    """Проверяет извлечение корректного correlation ID."""
    correlation_id = str(uuid4())

    result = extract_correlation_id(
        (("x-correlation-id", correlation_id),),
    )

    assert result == correlation_id


def test_missing_correlation_id() -> None:
    """Проверяет генерацию отсутствующего идентификатора."""
    result = extract_correlation_id(())

    assert UUID(result).version == 4


@pytest.mark.parametrize(
    "value",
    [
        "",
        "invalid-id",
        "a" * 1000,
        b"invalid-bytes",
        "private@example.com",
        "Bearer secret-token",
    ],
)
def test_invalid_correlation_id(value) -> None:
    """Проверяет замену некорректных идентификаторов."""
    result = extract_correlation_id(
        (("x-correlation-id", value),),
    )

    assert UUID(result).version == 4

    assert result != value


def test_duplicate_correlation_id() -> None:
    """Проверяет обработку дублирующихся metadata."""
    first = str(uuid4())
    second = str(uuid4())

    result = extract_correlation_id(
        (
            ("x-correlation-id", first),
            ("x-correlation-id", second),
        ),
    )

    assert UUID(result).version == 4

    assert result not in {first, second}


def test_none_metadata() -> None:
    """Проверяет обработку отсутствующих metadata."""
    result = extract_correlation_id(None)

    assert UUID(result).version == 4
