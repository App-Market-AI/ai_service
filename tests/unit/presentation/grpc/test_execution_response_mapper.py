from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from ai.v1 import ai_execution_pb2

from src.application.schemas.claim_research import (
    ClaimResearchResponseDTO,
    ResearchAssignmentDTO,
)
from src.application.schemas.execution_context import (
    ExecutionContextDTO,
)
from src.application.schemas.heartbeat import (
    HeartbeatBatchResponseDTO,
    HeartbeatResultDTO,
)
from src.domain.research.heartbeat import (
    LeaseHeartbeatStatus,
)
from src.presentation.grpc.mappers.execution_response import (
    ExecutionResponseMapper,
)


def test_map_claim_assignment():
    """Сохраняет идентификаторы и параметры владения."""
    now = datetime.now(UTC)

    assignment = ResearchAssignmentDTO(
        run_id=uuid4(),
        tenant_id=125,
        worker_id="worker-test",
        attempt=2,
        fence=3,
        lease_until=now + timedelta(seconds=60),
        deadline_at=now + timedelta(minutes=5),
    )

    result = ExecutionResponseMapper.map_assignment(
        assignment,
    )

    assert result.run_id == str(assignment.run_id)
    assert result.tenant_id == "125"
    assert result.worker_id == "worker-test"
    assert result.attempt == 2
    assert result.fence == 3

    assert (
        result.lease_until.ToDatetime(
            tzinfo=UTC,
        )
        == assignment.lease_until
    )

    assert (
        result.deadline_at.ToDatetime(
            tzinfo=UTC,
        )
        == assignment.deadline_at
    )


def test_map_execution_context():
    """Сохраняет неизменяемый контекст выполнения."""
    now = datetime.now(UTC)

    context = ExecutionContextDTO(
        run_id=uuid4(),
        tenant_id=125,
        user_id=100,
        worker_id="worker-test",
        attempt=1,
        fence=1,
        query="Analyze application reviews",
        request_json="{}",
        identity_snapshot_json="{}",
        effective_limits_json="{}",
        payload_schema_version=1,
        state_schema_version=1,
        graph_version="v1",
        model_policy_version="v1",
        lease_until=now + timedelta(seconds=60),
        deadline_at=now + timedelta(minutes=5),
    )

    result = ExecutionResponseMapper.map_execution_context(
        context,
    )

    assert result.run_id == str(context.run_id)
    assert result.tenant_id == "125"
    assert result.user_id == "100"
    assert result.worker_id == context.worker_id
    assert result.fence == context.fence
    assert result.query == context.query
    assert result.request_json == context.request_json
    assert result.identity_snapshot_json == (context.identity_snapshot_json)
    assert result.effective_limits_json == (context.effective_limits_json)
    assert result.payload_schema_version == 1
    assert result.state_schema_version == 1
    assert result.graph_version == "v1"
    assert result.model_policy_version == "v1"

    assert (
        result.lease_until.ToDatetime(
            tzinfo=UTC,
        )
        == context.lease_until
    )


def test_map_empty_claim_response():
    """Сохраняет окончательный результат без назначений."""
    response = ClaimResearchResponseDTO(
        assignments=(),
        execution_contexts=(),
        finalized=True,
    )

    result = ExecutionResponseMapper.map_claim_research(
        response,
    )

    assert result.finalized
    assert not result.assignments
    assert not result.execution_contexts


def test_map_unfinalized_claim_response():
    """Не изменяет признак завершённости Claim."""
    response = ClaimResearchResponseDTO(
        assignments=(),
        finalized=False,
    )

    result = ExecutionResponseMapper.map_claim_research(
        response,
    )

    assert not result.finalized


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (
            LeaseHeartbeatStatus.EXTENDED,
            ai_execution_pb2.HEARTBEAT_STATUS_EXTENDED,
        ),
        (
            LeaseHeartbeatStatus.LEASE_LOST,
            ai_execution_pb2.HEARTBEAT_STATUS_LEASE_LOST,
        ),
        (
            LeaseHeartbeatStatus.CANCEL_REQUESTED,
            ai_execution_pb2.HEARTBEAT_STATUS_CANCEL_REQUESTED,
        ),
        (
            LeaseHeartbeatStatus.DEADLINE_EXCEEDED,
            ai_execution_pb2.HEARTBEAT_STATUS_DEADLINE_EXCEEDED,
        ),
    ],
)
def test_map_heartbeat_status(status, expected):
    """Сохраняет результат проверки Worker Lease."""
    lease_until = (
        datetime.now(UTC) + timedelta(seconds=60)
        if status == LeaseHeartbeatStatus.EXTENDED
        else None
    )

    response = HeartbeatResultDTO(
        run_id=uuid4(),
        tenant_id=125,
        fence=2,
        status=status,
        lease_until=lease_until,
    )

    result = ExecutionResponseMapper.map_heartbeat_result(
        response,
    )

    assert result.status == expected
    assert result.fence == 2

    assert result.HasField("lease_until") == (lease_until is not None)


def test_map_heartbeat_batch():
    """Сохраняет результаты нескольких исследований."""
    response = HeartbeatBatchResponseDTO(
        results=(
            HeartbeatResultDTO(
                run_id=uuid4(),
                tenant_id=125,
                fence=1,
                status=LeaseHeartbeatStatus.LEASE_LOST,
            ),
            HeartbeatResultDTO(
                run_id=uuid4(),
                tenant_id=133,
                fence=2,
                status=LeaseHeartbeatStatus.CANCEL_REQUESTED,
            ),
        ),
    )

    result = ExecutionResponseMapper.map_heartbeat_batch(
        response,
    )

    assert len(result.results) == 2
    assert result.results[0].tenant_id == "125"
    assert result.results[1].tenant_id == "133"
