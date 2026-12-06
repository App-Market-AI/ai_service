import json
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.domain.research.claim_errors import (
    ClaimConsistencyError,
)
from src.infrastructure.postgres.mappers.execution_context_mapper import (
    ExecutionContextMapper,
)


@pytest.fixture
def execution_row():
    """Создаёт snapshot назначенного исследования."""
    now = datetime.now(UTC)

    return {
        "run_id": uuid4(),
        "tenant_id": 125,
        "user_id": 408,
        "worker_id": "worker-01",
        "attempt": 1,
        "fence": 1,
        "request": {
            "query": "Analyze Spotify reviews",
        },
        "identity_snapshot": {
            "tenant_id": "125",
            "user_id": "408",
        },
        "effective_limits": {
            "max_total_tokens": 50_000,
        },
        "payload_schema_version": 1,
        "state_schema_version": 1,
        "graph_version": "1",
        "model_policy_version": "1",
        "lease_until": now + timedelta(seconds=60),
        "deadline_at": now + timedelta(seconds=120),
    }


def test_execution_context_mapping(
    execution_row,
):
    """Преобразует PostgreSQL snapshot в DTO."""
    context = ExecutionContextMapper.to_dto(
        execution_row,
    )

    assert context.run_id == execution_row["run_id"]

    assert context.query == "Analyze Spotify reviews"

    assert context.fence == 1

    assert json.loads(
        context.effective_limits_json,
    ) == {
        "max_total_tokens": 50_000,
    }


def test_execution_context_is_immutable(
    execution_row,
):
    """Запрещает изменение контекста после создания."""
    context = ExecutionContextMapper.to_dto(
        execution_row,
    )

    with pytest.raises(FrozenInstanceError):
        context.fence = 2


@pytest.mark.parametrize(
    "invalid_request",
    [
        None,
        [],
        {},
        {"query": ""},
        {"query": " "},
        {"query": 125},
    ],
)
def test_invalid_execution_request(
    execution_row,
    invalid_request,
):
    """Отклоняет некорректный snapshot запроса."""
    execution_row["request"] = invalid_request

    with pytest.raises(
        ClaimConsistencyError,
    ):
        ExecutionContextMapper.to_dto(
            execution_row,
        )
