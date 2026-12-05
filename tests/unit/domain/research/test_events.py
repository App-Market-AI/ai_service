import json
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from src.domain.research.events import (
    ResearchEvent,
    ResearchEventType,
)


@pytest.fixture
def event():
    """Создаёт корректное событие принятия Run."""
    return ResearchEvent(
        run_id=uuid4(),
        seq=1,
        event_type=ResearchEventType.RUN_ACCEPTED,
        payload_json='{"status":"accepted"}',
        created_at=datetime.now(UTC),
    )


def test_valid_event(event):
    """Проверяет создание корректного события."""
    assert event.seq == 1

    assert event.event_type == (ResearchEventType.RUN_ACCEPTED)

    assert json.loads(event.payload_json) == {
        "status": "accepted",
    }


def test_event_is_immutable(event):
    """Проверяет неизменяемость события."""
    with pytest.raises(FrozenInstanceError):
        event.seq = 2


@pytest.mark.parametrize(
    "seq",
    [0, -1, True, 2**63],
)
def test_invalid_event_sequence(event, seq):
    """Проверяет допустимый диапазон sequence."""
    with pytest.raises(ValueError):
        replace(event, seq=seq)


def test_nil_run_id(event):
    """Проверяет запрет пустого UUID."""
    with pytest.raises(ValueError):
        replace(
            event,
            run_id=UUID(int=0),
        )


def test_invalid_event_type(event):
    """Проверяет использование типизированного EventType."""
    with pytest.raises(ValueError):
        replace(
            event,
            event_type="unsupported",
        )


def test_naive_datetime(event):
    """Проверяет обязательное наличие timezone."""
    with pytest.raises(ValueError):
        replace(
            event,
            created_at=datetime(2026, 12, 5),
        )


@pytest.mark.parametrize(
    "payload_json",
    [
        "",
        "{",
        "null",
        "[]",
        '"text"',
        "123",
        '{"value": NaN}',
        '{"value": Infinity}',
        '{"value": -Infinity}',
    ],
)
def test_invalid_event_payload(event, payload_json):
    """Проверяет запрет некорректного JSON payload."""
    with pytest.raises(ValueError):
        replace(
            event,
            payload_json=payload_json,
        )


def test_payload_size_limit(event):
    """Проверяет ограничение размера payload."""
    payload = json.dumps({"text": "x" * 4096})

    with pytest.raises(
        ValueError,
        match="size limit",
    ):
        replace(
            event,
            payload_json=payload,
        )


def test_utf8_payload_size_limit(event):
    """Проверяет ограничение размера именно в байтах."""
    payload = json.dumps(
        {"text": "я" * 3000},
        ensure_ascii=False,
    )

    with pytest.raises(ValueError):
        replace(
            event,
            payload_json=payload,
        )


def test_payload_normalization(event):
    """Проверяет стабильное представление JSON."""
    first = replace(
        event,
        payload_json='{"b":2,"a":1}',
    )

    second = replace(
        event,
        payload_json='{"a":1,"b":2}',
    )

    assert first.payload_json == second.payload_json


@pytest.mark.parametrize(
    "event_type",
    list(ResearchEventType),
)
def test_supported_event_types(event, event_type):
    """Проверяет все поддерживаемые типы событий."""
    updated = replace(
        event,
        event_type=event_type,
    )

    assert updated.event_type == event_type
