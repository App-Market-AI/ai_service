from uuid import uuid4

import pytest
from ai.v1 import ai_execution_pb2

from src.domain.research.errors import InvalidArgumentError
from src.presentation.grpc.mappers.execution_request import (
    ExecutionRequestMapper,
)


def test_map_claim_research():
    """Преобразует корректный запрос Claim в DTO."""
    request_id = uuid4()

    request = ai_execution_pb2.ClaimResearchRequest(
        worker_id="worker-test",
        claim_request_id=str(request_id),
        max_n=5,
        wait_ms=5000,
    )

    result = ExecutionRequestMapper.map_claim_research(
        request,
    )

    assert result.worker_id == "worker-test"
    assert result.claim_request_id == request_id
    assert result.max_n == 5
    assert result.wait_ms == 5000


@pytest.mark.parametrize(
    ("max_n", "wait_ms"),
    [
        (0, 0),
        (11, 0),
        (1, 10001),
    ],
)
def test_map_invalid_claim_research(
    max_n,
    wait_ms,
):
    """Отклоняет недопустимые параметры Claim."""
    request = ai_execution_pb2.ClaimResearchRequest(
        worker_id="worker-test",
        claim_request_id=str(uuid4()),
        max_n=max_n,
        wait_ms=wait_ms,
    )

    with pytest.raises(InvalidArgumentError):
        ExecutionRequestMapper.map_claim_research(
            request,
        )


def test_map_heartbeat_batch():
    """Формирует DTO пакетного Heartbeat."""
    run_id = uuid4()

    request = ai_execution_pb2.HeartbeatBatchRequest(
        worker_id="worker-test",
        items=[
            ai_execution_pb2.HeartbeatItem(
                run_id=str(run_id),
                tenant_id="125",
                fence=3,
            ),
        ],
    )

    result = ExecutionRequestMapper.map_heartbeat_batch(
        request,
    )

    assert result.worker_id == "worker-test"
    assert len(result.items) == 1
    assert result.items[0].run_id == run_id
    assert result.items[0].tenant_id == 125
    assert result.items[0].fence == 3


@pytest.mark.parametrize(
    "tenant_id",
    [
        "",
        "0",
        "-1",
        "invalid",
        "9223372036854775808",
        "1.5",
        "１２５",
    ],
)
def test_invalid_heartbeat_tenant(tenant_id):
    """Отклоняет недопустимые идентификаторы tenant."""
    request = ai_execution_pb2.HeartbeatBatchRequest(
        worker_id="worker-test",
        items=[
            ai_execution_pb2.HeartbeatItem(
                run_id=str(uuid4()),
                tenant_id=tenant_id,
                fence=1,
            ),
        ],
    )

    with pytest.raises(InvalidArgumentError):
        ExecutionRequestMapper.map_heartbeat_batch(
            request,
        )


def test_heartbeat_duplicate_runs():
    """Запрещает повторение исследования внутри одного batch."""
    item = ai_execution_pb2.HeartbeatItem(
        run_id=str(uuid4()),
        tenant_id="125",
        fence=1,
    )

    request = ai_execution_pb2.HeartbeatBatchRequest(
        worker_id="worker-test",
        items=[item, item],
    )

    with pytest.raises(InvalidArgumentError):
        ExecutionRequestMapper.map_heartbeat_batch(
            request,
        )


def test_empty_heartbeat_batch():
    """Отклоняет пустой пакет Heartbeat."""
    request = ai_execution_pb2.HeartbeatBatchRequest(
        worker_id="worker-test",
    )

    with pytest.raises(InvalidArgumentError):
        ExecutionRequestMapper.map_heartbeat_batch(
            request,
        )
