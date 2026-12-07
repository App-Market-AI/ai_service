from dataclasses import replace
from datetime import (
    UTC,
    datetime,
    timedelta,
    timezone,
)
from uuid import uuid4

import pytest
from ai.v1 import (
    ai_execution_pb2,
    ai_service_pb2,
)

from src.application.schemas.research_finalization import (
    ResearchFinalizationResultDTO,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.finalization import FinalizationStatus
from src.presentation.grpc.mappers.finalization_response import (
    FinalizationResponseMapper,
)


@pytest.fixture
def completed_result():
    """Создаёт результат успешной финализации."""
    return ResearchFinalizationResultDTO(
        run_id=uuid4(),
        tenant_id=125,
        fence=1,
        finalization_request_id=uuid4(),
        status=FinalizationStatus.APPLIED,
        run_status=ResearchStatus.SUCCEEDED,
        finalized_at=datetime(
            2026,
            12,
            8,
            12,
            30,
            15,
            123456,
            tzinfo=UTC,
        ),
        event_seq=5,
    )


@pytest.fixture
def failed_result(
    completed_result,
):
    """Создаёт результат финализации с ошибкой."""
    return replace(
        completed_result,
        run_status=ResearchStatus.FAILED,
    )


@pytest.fixture
def rejected_result(
    completed_result,
):
    """Создаёт результат отклонённой финализации."""
    return ResearchFinalizationResultDTO(
        run_id=completed_result.run_id,
        tenant_id=completed_result.tenant_id,
        fence=completed_result.fence,
        finalization_request_id=(completed_result.finalization_request_id),
        status=FinalizationStatus.LEASE_LOST,
    )


def test_map_completed_research(
    completed_result,
):
    """Формирует protobuf-ответ успешной финализации."""
    response = FinalizationResponseMapper.map_complete_research(
        completed_result,
    )

    assert isinstance(
        response,
        ai_execution_pb2.CompleteResearchResponse,
    )

    assert response.HasField(
        "result",
    )

    result = response.result

    assert result.run_id == str(
        completed_result.run_id,
    )

    assert result.tenant_id == str(
        completed_result.tenant_id,
    )

    assert result.fence == completed_result.fence

    assert result.finalization_request_id == str(
        completed_result.finalization_request_id,
    )

    assert result.status == (ai_execution_pb2.FINALIZATION_STATUS_APPLIED)

    assert result.HasField(
        "run_status",
    )

    assert result.run_status == (ai_service_pb2.SUCCEEDED)

    assert result.HasField(
        "finalized_at",
    )

    assert (
        result.finalized_at.ToDatetime(
            tzinfo=UTC,
        )
        == completed_result.finalized_at
    )

    assert result.HasField(
        "event_seq",
    )

    assert result.event_seq == (completed_result.event_seq)


def test_map_failed_research(
    failed_result,
):
    """Формирует protobuf-ответ финализации с ошибкой."""
    response = FinalizationResponseMapper.map_fail_research(
        failed_result,
    )

    assert isinstance(
        response,
        ai_execution_pb2.FailResearchResponse,
    )

    assert response.HasField(
        "result",
    )

    result = response.result

    assert result.run_id == str(
        failed_result.run_id,
    )

    assert result.tenant_id == str(
        failed_result.tenant_id,
    )

    assert result.fence == failed_result.fence

    assert result.finalization_request_id == str(
        failed_result.finalization_request_id,
    )

    assert result.status == (ai_execution_pb2.FINALIZATION_STATUS_APPLIED)

    assert result.HasField(
        "run_status",
    )

    assert result.run_status == (ai_service_pb2.FAILED)

    assert result.HasField(
        "finalized_at",
    )

    assert (
        result.finalized_at.ToDatetime(
            tzinfo=UTC,
        )
        == failed_result.finalized_at
    )

    assert result.HasField(
        "event_seq",
    )

    assert result.event_seq == failed_result.event_seq


@pytest.mark.parametrize(
    ("domain_status", "proto_status"),
    [
        (
            FinalizationStatus.LEASE_LOST,
            ai_execution_pb2.FINALIZATION_STATUS_LEASE_LOST,
        ),
        (
            FinalizationStatus.CANCEL_REQUESTED,
            ai_execution_pb2.FINALIZATION_STATUS_CANCEL_REQUESTED,
        ),
        (
            FinalizationStatus.DEADLINE_EXCEEDED,
            ai_execution_pb2.FINALIZATION_STATUS_DEADLINE_EXCEEDED,
        ),
        (
            FinalizationStatus.ALREADY_TERMINAL,
            ai_execution_pb2.FINALIZATION_STATUS_ALREADY_TERMINAL,
        ),
    ],
)
def test_map_complete_rejection_status(
    rejected_result,
    domain_status,
    proto_status,
):
    """Преобразует все допустимые отказы CompleteResearch."""
    result = replace(
        rejected_result,
        status=domain_status,
    )

    response = FinalizationResponseMapper.map_complete_research(
        result,
    )

    assert response.result.status == proto_status

    assert not response.result.HasField(
        "run_status",
    )

    assert not response.result.HasField(
        "finalized_at",
    )

    assert not response.result.HasField(
        "event_seq",
    )


@pytest.mark.parametrize(
    ("domain_status", "proto_status"),
    [
        (
            FinalizationStatus.LEASE_LOST,
            ai_execution_pb2.FINALIZATION_STATUS_LEASE_LOST,
        ),
        (
            FinalizationStatus.CANCEL_REQUESTED,
            ai_execution_pb2.FINALIZATION_STATUS_CANCEL_REQUESTED,
        ),
        (
            FinalizationStatus.DEADLINE_EXCEEDED,
            ai_execution_pb2.FINALIZATION_STATUS_DEADLINE_EXCEEDED,
        ),
        (
            FinalizationStatus.ALREADY_TERMINAL,
            ai_execution_pb2.FINALIZATION_STATUS_ALREADY_TERMINAL,
        ),
    ],
)
def test_map_fail_rejection_status(
    rejected_result,
    domain_status,
    proto_status,
):
    """Преобразует все допустимые отказы FailResearch."""
    result = replace(
        rejected_result,
        status=domain_status,
    )

    response = FinalizationResponseMapper.map_fail_research(
        result,
    )

    assert response.result.status == proto_status

    assert not response.result.HasField(
        "run_status",
    )

    assert not response.result.HasField(
        "finalized_at",
    )

    assert not response.result.HasField(
        "event_seq",
    )


def test_reject_failed_status_in_complete_response(
    failed_result,
):
    """Запрещает FAILED в применённой команде CompleteResearch."""
    with pytest.raises(
        ValueError,
        match="Invalid complete research result status",
    ):
        FinalizationResponseMapper.map_complete_research(
            failed_result,
        )


def test_reject_succeeded_status_in_fail_response(
    completed_result,
):
    """Запрещает SUCCEEDED в применённой команде FailResearch."""
    with pytest.raises(
        ValueError,
        match="Invalid fail research result status",
    ):
        FinalizationResponseMapper.map_fail_research(
            completed_result,
        )


def test_preserves_timestamp_microseconds(
    completed_result,
):
    """Сохраняет микросекундную точность времени финализации."""
    response = FinalizationResponseMapper.map_complete_research(
        completed_result,
    )

    assert response.result.finalized_at.nanos == (123456000)

    assert (
        response.result.finalized_at.ToDatetime(
            tzinfo=UTC,
        )
        == completed_result.finalized_at
    )


def test_converts_non_utc_timestamp(
    completed_result,
):
    """Преобразует timezone-aware datetime в UTC Timestamp."""
    local_timezone = timezone(
        timedelta(hours=8),
    )

    result = replace(
        completed_result,
        finalized_at=datetime(
            2026,
            12,
            8,
            20,
            30,
            15,
            123456,
            tzinfo=local_timezone,
        ),
    )

    response = FinalizationResponseMapper.map_complete_research(
        result,
    )

    assert response.result.finalized_at.ToDatetime(
        tzinfo=UTC,
    ) == datetime(
        2026,
        12,
        8,
        12,
        30,
        15,
        123456,
        tzinfo=UTC,
    )


def test_preserves_bigint_identifiers(
    completed_result,
):
    """Сохраняет значения идентификаторов PostgreSQL BIGINT."""
    max_bigint = 2**63 - 1

    result = replace(
        completed_result,
        tenant_id=max_bigint,
        fence=max_bigint,
        event_seq=max_bigint,
    )

    response = FinalizationResponseMapper.map_complete_research(
        result,
    )

    assert response.result.tenant_id == str(
        max_bigint,
    )

    assert response.result.fence == max_bigint

    assert response.result.event_seq == max_bigint


def test_complete_response_protobuf_roundtrip(
    completed_result,
):
    """Сохраняет все поля после сериализации protobuf."""
    response = FinalizationResponseMapper.map_complete_research(
        completed_result,
    )

    serialized = response.SerializeToString()

    restored = ai_execution_pb2.CompleteResearchResponse()

    restored.ParseFromString(
        serialized,
    )

    assert restored == response

    assert restored.result.HasField(
        "run_status",
    )

    assert restored.result.HasField(
        "finalized_at",
    )

    assert restored.result.HasField(
        "event_seq",
    )


def test_fail_response_protobuf_roundtrip(
    failed_result,
):
    """Сохраняет терминальные поля FailResearch."""
    response = FinalizationResponseMapper.map_fail_research(
        failed_result,
    )

    serialized = response.SerializeToString()

    restored = ai_execution_pb2.FailResearchResponse()

    restored.ParseFromString(
        serialized,
    )

    assert restored == response

    assert restored.result.run_status == (ai_service_pb2.FAILED)


def test_rejected_response_protobuf_roundtrip(
    rejected_result,
):
    """Не добавляет терминальные поля отклонённому ответу."""
    response = FinalizationResponseMapper.map_complete_research(
        rejected_result,
    )

    serialized = response.SerializeToString()

    restored = ai_execution_pb2.CompleteResearchResponse()

    restored.ParseFromString(
        serialized,
    )

    assert restored == response

    assert not restored.result.HasField(
        "run_status",
    )

    assert not restored.result.HasField(
        "finalized_at",
    )

    assert not restored.result.HasField(
        "event_seq",
    )


def test_complete_response_is_deterministic(
    completed_result,
):
    """Формирует одинаковый ответ для одного результата."""
    first = FinalizationResponseMapper.map_complete_research(
        completed_result,
    )

    second = FinalizationResponseMapper.map_complete_research(
        completed_result,
    )

    assert first == second

    assert first.SerializeToString(
        deterministic=True,
    ) == second.SerializeToString(
        deterministic=True,
    )


def test_fail_response_is_deterministic(
    failed_result,
):
    """Сохраняет одинаковый ответ повторной команды FailResearch."""
    first = FinalizationResponseMapper.map_fail_research(
        failed_result,
    )

    second = FinalizationResponseMapper.map_fail_research(
        failed_result,
    )

    assert first == second

    assert first.SerializeToString(
        deterministic=True,
    ) == second.SerializeToString(
        deterministic=True,
    )
