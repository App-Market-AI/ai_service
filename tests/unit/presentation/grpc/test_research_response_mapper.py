from datetime import (
    UTC,
    date,
    datetime,
    timedelta,
    timezone,
)
from decimal import Decimal
from uuid import uuid4

import pytest
from ai.v1 import ai_service_pb2
from google.protobuf.timestamp_pb2 import Timestamp

from src.application.schemas import (
    AnswerDTO,
    CancelRunResponseDTO,
    CitationDTO,
    ClaimDTO,
    DateRangeDTO,
    GetRunResponseDTO,
    MetricDTO,
    RunEventDTO,
    StartResearchResponseDTO,
    UsageDTO,
)
from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
    ResultKind,
)
from src.presentation.grpc.mappers.research_response import (
    ResearchResponseMapper,
    format_datetime,
)


@pytest.fixture
def mapper():
    """Создаёт Response Mapper."""
    return ResearchResponseMapper()


@pytest.fixture
def deadline_at():
    """Создаёт deadline исследования."""
    return datetime.now(UTC) + timedelta(seconds=120)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (
            ResearchStatus.ACCEPTED,
            ai_service_pb2.ACCEPTED,
        ),
        (
            ResearchStatus.RUNNING,
            ai_service_pb2.RUNNING,
        ),
        (
            ResearchStatus.SUCCEEDED,
            ai_service_pb2.SUCCEEDED,
        ),
        (
            ResearchStatus.FAILED,
            ai_service_pb2.FAILED,
        ),
        (
            ResearchStatus.CANCELLED,
            ai_service_pb2.CANCELLED,
        ),
    ],
)
def test_map_start_research(mapper, status, expected):
    """Проверяет преобразование статусов StartResearch."""
    run_id = uuid4()

    response = mapper.map_start_research(
        StartResearchResponseDTO(
            run_id=run_id,
            status=status,
        )
    )

    assert response.run_id == str(run_id)
    assert response.status == expected


def test_map_cancel_run(mapper):
    """Проверяет преобразование ответа отмены."""
    response = mapper.map_cancel_run(
        CancelRunResponseDTO(
            status=ResearchStatus.RUNNING,
            cancel_requested=True,
        )
    )

    assert response.status == ai_service_pb2.RUNNING
    assert response.cancel_requested is True


def test_map_running_run(mapper, deadline_at):
    """Проверяет отсутствие результата у RUNNING."""
    response = mapper.map_get_run(
        GetRunResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.RUNNING,
            deadline_at=deadline_at,
            event_seq=3,
        )
    )

    assert response.run.status == ai_service_pb2.RUNNING

    assert response.run.event_seq == 3

    assert not response.run.HasField("answer")

    assert not response.run.HasField("usage")

    assert not response.run.HasField("expires_at")


def test_map_failed_run(mapper, deadline_at):
    """Проверяет сериализацию ошибки исследования."""
    response = mapper.map_get_run(
        GetRunResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.FAILED,
            deadline_at=deadline_at,
            error_code=ResearchErrorCode.INTERNAL_ERROR,
            usage=UsageDTO(),
        )
    )

    assert response.run.status == ai_service_pb2.FAILED

    assert response.run.error_code == "internal_error"

    assert response.run.HasField("usage")

    assert not response.run.HasField("answer")


def test_map_usage_preserves_precision(mapper):
    """Проверяет сохранение точности денежных значений."""
    response = mapper.map_usage(
        UsageDTO(
            tokens_in=2**53 + 1,
            tokens_out=500,
            cost_usd=Decimal("0.000123456"),
            unknown_reserved_usd=Decimal("0.00001"),
            estimated=True,
            usage_version=2,
            unknown_reserved_tokens=1000,
        )
    )

    assert response.tokens_in == 2**53 + 1

    assert response.cost_usd == "0.000123456"

    assert response.unknown_reserved_usd == "0.00001"

    assert response.usage_version == 2

    assert response.unknown_reserved_tokens == 1000


def test_map_full_answer(mapper, deadline_at):
    """Проверяет преобразование сложного аналитического ответа."""
    period = DateRangeDTO(
        date_from=date(2026, 1, 1),
        date_to=date(2026, 9, 30),
    )

    response = mapper.map_get_run(
        GetRunResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.SUCCEEDED,
            deadline_at=deadline_at,
            result_kind=ResultKind.FULL,
            usage=UsageDTO(
                tokens_in=1000,
                tokens_out=200,
                cost_usd=Decimal("0.001"),
            ),
            answer=AnswerDTO(
                text="Spotify has mixed reviews.",
                period=period,
                requested_period=period,
                limitations=("Sample dataset",),
                citations=(
                    CitationDTO(
                        evidence_id="evidence-1",
                        app_id="com.spotify.music",
                        review_id="review-1",
                        version="1",
                        quote="Test review",
                    ),
                ),
                metrics=(
                    MetricDTO(
                        metric_id="metric-1",
                        name="average_rating",
                        value=Decimal("2.55"),
                        unit="stars",
                        data_version="1",
                        app_id="com.spotify.music",
                        country="us",
                        language="en",
                        source_rpc="GetAppReviewSummary",
                        period=period,
                    ),
                ),
                claims=(
                    ClaimDTO(
                        claim_id="claim-1",
                        text="Average rating is 2.55",
                        metric_ids=("metric-1",),
                    ),
                ),
            ),
        )
    )

    answer = response.run.answer

    assert response.run.status == ai_service_pb2.SUCCEEDED

    assert response.run.result_kind == ai_service_pb2.FULL

    assert len(answer.citations) == 1

    assert len(answer.metrics) == 1

    assert answer.metrics[0].value == "2.55"

    assert answer.metrics[0].metric_id == "metric-1"

    assert answer.claims[0].metric_ids[0] == "metric-1"

    assert answer.period.date_from == "2026-01-01"

    assert answer.HasField("requested_period")


def test_map_metric_without_period(mapper):
    """Проверяет отсутствие выдуманного периода."""
    response = mapper.map_metric(
        MetricDTO(
            metric_id="metric-1",
            name="installs",
            value=Decimal(9007199254740993),
            unit="installs",
            data_version="1",
            app_id="com.spotify.music",
            country="us",
            language="en",
            source_rpc="GetAppDetails",
        )
    )

    assert response.value == "9007199254740993"

    assert not response.HasField("period")

    assert not response.HasField("snapshot_id")


def test_map_event(mapper):
    """Проверяет сериализацию событий."""
    run_id = uuid4()

    created_at = datetime(
        2026,
        12,
        4,
        10,
        0,
        tzinfo=UTC,
    )

    response = mapper.map_run_event(
        RunEventDTO(
            run_id=run_id,
            seq=10,
            event_type="run_started",
            payload_json='{"status":"running"}',
            created_at=created_at,
        )
    )

    assert response.run_id == str(run_id)

    assert response.seq == 10

    assert response.type == "run_started"

    assert response.HasField("created_at")

    assert isinstance(
        response.created_at,
        Timestamp,
    )

    assert response.created_at.ToDatetime(tzinfo=UTC) == created_at

    assert response.created_at.ToJsonString() == "2026-12-04T10:00:00Z"


def test_datetime_converted_to_utc():
    """Проверяет преобразование локального времени в UTC."""
    value = datetime(
        2026,
        12,
        4,
        18,
        0,
        tzinfo=timezone(
            timedelta(hours=8),
        ),
    )

    timestamp = format_datetime(value)

    assert isinstance(timestamp, Timestamp)

    assert timestamp.ToDatetime(tzinfo=UTC) == datetime(
        2026,
        12,
        4,
        10,
        0,
        tzinfo=UTC,
    )

    assert timestamp.ToJsonString() == ("2026-12-04T10:00:00Z")


def test_naive_datetime_rejected():
    """Проверяет запрет сериализации даты без timezone."""
    with pytest.raises(ValueError):
        format_datetime(
            datetime(2026, 12, 4),
        )


def test_protobuf_round_trip(mapper):
    """Проверяет сериализацию и десериализацию protobuf."""
    original = mapper.map_start_research(
        StartResearchResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.ACCEPTED,
        )
    )

    decoded = ai_service_pb2.StartResearchResponse.FromString(
        original.SerializeToString(),
    )

    assert decoded == original


def test_map_run_deadline_timestamp(mapper):
    """Проверяет преобразование deadline в Timestamp."""
    deadline_at = datetime(
        2026,
        12,
        4,
        12,
        30,
        tzinfo=UTC,
    )

    response = mapper.map_get_run(
        GetRunResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.RUNNING,
            deadline_at=deadline_at,
        )
    )

    assert response.run.HasField("deadline_at")

    assert response.run.deadline_at.ToDatetime(tzinfo=UTC) == deadline_at


def test_map_run_expiration_timestamp(mapper):
    """Проверяет преобразование срока хранения Run."""
    deadline_at = datetime(
        2026,
        12,
        4,
        12,
        30,
        tzinfo=UTC,
    )

    expires_at = deadline_at + timedelta(days=30)

    response = mapper.map_get_run(
        GetRunResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.SUCCEEDED,
            deadline_at=deadline_at,
            expires_at=expires_at,
            result_kind=ResultKind.FULL,
            answer=AnswerDTO(
                text="Research completed",
            ),
            usage=UsageDTO(),
        )
    )

    assert response.run.HasField("expires_at")

    assert response.run.expires_at.ToDatetime(tzinfo=UTC) == expires_at


def test_map_metric_observed_timestamp(mapper):
    """Проверяет timestamp аналитической метрики."""
    observed_at = datetime(
        2026,
        12,
        4,
        10,
        0,
        tzinfo=UTC,
    )

    metric = mapper.map_metric(
        MetricDTO(
            metric_id="metric-1",
            name="average_rating",
            value=Decimal("2.55"),
            unit="stars",
            data_version="1",
            app_id="com.spotify.music",
            country="us",
            language="en",
            source_rpc="GetAppReviewSummary",
            observed_at=observed_at,
        )
    )

    assert metric.HasField("observed_at")

    assert metric.observed_at.ToDatetime(tzinfo=UTC) == observed_at


def test_map_metric_without_observed_timestamp(mapper):
    """Проверяет сохранение отсутствующего timestamp."""
    metric = mapper.map_metric(
        MetricDTO(
            metric_id="metric-1",
            name="installs",
            value=Decimal(1000000),
            unit="installs",
            data_version="1",
            app_id="com.spotify.music",
            country="us",
            language="en",
            source_rpc="GetAppDetails",
        )
    )

    assert not metric.HasField("observed_at")


def test_timestamp_preserves_microseconds():
    """Проверяет сохранение точности datetime."""
    value = datetime(
        2026,
        12,
        4,
        10,
        0,
        0,
        123456,
        tzinfo=UTC,
    )

    timestamp = format_datetime(value)

    assert timestamp.nanos == 123456000

    assert timestamp.ToDatetime(tzinfo=UTC) == value
