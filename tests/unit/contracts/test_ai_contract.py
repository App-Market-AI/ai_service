import pytest
from ai.v1 import (
    ai_service_pb2 as pb,
)
from google.protobuf.descriptor import FieldDescriptor
from google.protobuf.json_format import MessageToDict
from google.protobuf.timestamp_pb2 import Timestamp

pytestmark = pytest.mark.contract


EXPECTED_METHODS = {
    "StartResearch": (
        "StartResearchRequest",
        "StartResearchResponse",
        False,
    ),
    "GetRun": (
        "GetRunRequest",
        "GetRunResponse",
        False,
    ),
    "CancelRun": (
        "CancelRunRequest",
        "CancelRunResponse",
        False,
    ),
    "WatchRun": (
        "WatchRunRequest",
        "RunEvent",
        True,
    ),
}


def test_proto_package():
    """Проверяет неизменность protobuf package."""
    assert pb.DESCRIPTOR.package == "ai.v1"


def test_service_name():
    """Проверяет сохранение существующего имени сервиса."""
    service = pb.DESCRIPTOR.services_by_name["AIService"]

    assert service.full_name == "ai.v1.AIService"


def test_service_methods():
    """Проверяет наличие всех обязательных RPC."""
    service = pb.DESCRIPTOR.services_by_name["AIService"]

    assert {method.name for method in service.methods} == set(EXPECTED_METHODS)


@pytest.mark.parametrize(
    ("name", "expected"),
    EXPECTED_METHODS.items(),
)
def test_rpc_signature(name, expected):
    """Проверяет входной и выходной типы RPC."""
    service = pb.DESCRIPTOR.services_by_name["AIService"]

    method = service.methods_by_name[name]

    input_type, output_type, server_streaming = expected

    assert method.input_type.name == input_type

    assert method.output_type.name == output_type

    assert method.client_streaming is False

    assert method.server_streaming is server_streaming


@pytest.mark.parametrize(
    ("name", "number"),
    [
        ("RUN_STATUS_UNSPECIFIED", 0),
        ("ACCEPTED", 1),
        ("RUNNING", 2),
        ("SUCCEEDED", 3),
        ("FAILED", 4),
        ("CANCELLED", 5),
    ],
)
def test_run_status_numbers(name, number):
    """Защищает числовые значения существующего RunStatus."""
    assert pb.RunStatus.Value(name) == number


@pytest.mark.parametrize(
    ("name", "number"),
    [
        ("RESULT_KIND_UNSPECIFIED", 0),
        ("FULL", 1),
        ("PARTIAL", 2),
        ("NO_DATA", 3),
        ("OUT_OF_SCOPE", 4),
        ("CLARIFY", 5),
    ],
)
def test_result_kind_numbers(name, number):
    """Проверяет числовые значения ResultKind."""
    assert pb.ResultKind.Value(name) == number


@pytest.mark.parametrize(
    ("field_name", "number", "field_type"),
    [
        (
            "request_id",
            1,
            FieldDescriptor.TYPE_STRING,
        ),
        (
            "query",
            2,
            FieldDescriptor.TYPE_STRING,
        ),
        (
            "tenant_id",
            3,
            FieldDescriptor.TYPE_STRING,
        ),
        (
            "user_id",
            4,
            FieldDescriptor.TYPE_STRING,
        ),
        (
            "limits",
            5,
            FieldDescriptor.TYPE_MESSAGE,
        ),
    ],
)
def test_start_research_backward_compatibility(
    field_name,
    number,
    field_type,
):
    """Защищает существующие поля StartResearchRequest."""
    field = pb.StartResearchRequest.DESCRIPTOR.fields_by_name[field_name]

    assert field.number == number

    assert field.type == field_type


@pytest.mark.parametrize(
    ("field_name", "number"),
    [
        ("run_id", 1),
        ("status", 2),
    ],
)
def test_start_research_response_field_numbers(
    field_name,
    number,
):
    """Защищает существующие поля StartResearchResponse."""
    field = pb.StartResearchResponse.DESCRIPTOR.fields_by_name[field_name]

    assert field.number == number


@pytest.mark.parametrize(
    ("field_name", "number", "field_type"),
    [
        (
            "max_cost_usd",
            1,
            FieldDescriptor.TYPE_STRING,
        ),
        (
            "max_tool_calls",
            2,
            FieldDescriptor.TYPE_UINT32,
        ),
        (
            "deadline_seconds",
            3,
            FieldDescriptor.TYPE_UINT32,
        ),
        (
            "max_total_tokens",
            4,
            FieldDescriptor.TYPE_UINT64,
        ),
    ],
)
def test_limit_fields(
    field_name,
    number,
    field_type,
):
    """Проверяет поля и presence semantics Limits."""
    field = pb.Limits.DESCRIPTOR.fields_by_name[field_name]

    assert field.number == number

    assert field.type == field_type

    assert field.has_presence


@pytest.mark.parametrize(
    "field_name",
    [
        "max_cost_usd",
        "max_tool_calls",
        "deadline_seconds",
        "max_total_tokens",
    ],
)
def test_optional_limits_are_absent_by_default(
    field_name,
):
    """Проверяет отсутствие непереданных ограничений."""
    limits = pb.Limits()

    assert not limits.HasField(field_name)


def test_explicit_zero_tool_limit():
    """Отличает нулевой лимит от отсутствующего значения."""
    limits = pb.Limits(
        max_tool_calls=0,
    )

    assert limits.HasField("max_tool_calls")

    assert limits.max_tool_calls == 0


def test_explicit_zero_cost_limit():
    """Отличает нулевой бюджет от отсутствующего бюджета."""
    limits = pb.Limits(
        max_cost_usd="0",
    )

    assert limits.HasField("max_cost_usd")

    assert limits.max_cost_usd == "0"


def test_missing_limits_message():
    """Проверяет отсутствие всей структуры Limits."""
    request = pb.StartResearchRequest()

    assert not request.HasField("limits")


def test_explicit_empty_limits_message():
    """Проверяет явно переданную пустую структуру Limits."""
    request = pb.StartResearchRequest(
        limits=pb.Limits(),
    )

    assert request.HasField("limits")

    assert not request.limits.HasField("max_cost_usd")


def test_start_research_serialization():
    """Проверяет бинарную сериализацию запроса."""
    request = pb.StartResearchRequest(
        request_id="550e8400-e29b-41d4-a716-446655440000",
        query="Analyze Spotify user reviews",
        tenant_id="125",
        user_id="408",
        limits=pb.Limits(
            max_cost_usd="0.05",
            max_tool_calls=20,
            deadline_seconds=120,
            max_total_tokens=50_000,
        ),
    )

    serialized = request.SerializeToString()

    restored = pb.StartResearchRequest.FromString(
        serialized,
    )

    assert restored == request

    assert restored.limits.max_cost_usd == "0.05"

    assert restored.limits.HasField("max_total_tokens")


def test_default_run_status():
    """Проверяет безопасный статус по умолчанию."""
    response = pb.StartResearchResponse()

    assert response.status == pb.RUN_STATUS_UNSPECIFIED


def test_running_run_has_no_answer():
    """Проверяет отсутствие ответа у незавершённого Run."""
    run = pb.ResearchRun(
        run_id="run-1",
        status=pb.RUNNING,
    )

    assert not run.HasField("answer")

    assert not run.HasField("error_code")

    assert run.result_kind == pb.RESULT_KIND_UNSPECIFIED


def test_failed_run_serialization():
    """Проверяет представление ошибки исследования."""
    run = pb.ResearchRun(
        run_id="run-1",
        status=pb.FAILED,
        error_code="analytics_unavailable",
    )

    restored = pb.ResearchRun.FromString(
        run.SerializeToString(),
    )

    assert restored.status == pb.FAILED

    assert restored.error_code == "analytics_unavailable"

    assert not restored.HasField("answer")


def test_answer_serialization():
    """Проверяет сериализацию структурированного ответа."""
    answer = pb.Answer(
        text="Example analytical answer",
        citations=[
            pb.Citation(
                evidence_id="evidence-1",
                app_id="com.example.app",
                review_id="review-1",
                version="7",
                quote="Example review",
            ),
        ],
        metrics=[
            pb.Metric(
                metric_id="metric-1",
                name="review_count",
                value="100",
                unit="count",
                data_version="version-1",
                app_id="com.example.app",
                source_rpc="GetAppReviewSummary",
            ),
        ],
        claims=[
            pb.Claim(
                claim_id="claim-1",
                text="The sample contains 100 reviews.",
                metric_ids=["metric-1"],
            ),
        ],
    )

    restored = pb.Answer.FromString(
        answer.SerializeToString(),
    )

    assert restored == answer

    assert restored.metrics[0].value == "100"

    assert restored.claims[0].metric_ids[0] == "metric-1"


def test_usage_preserves_decimal_strings():
    """Проверяет точность представления денежных значений."""
    usage = pb.Usage(
        cost_usd="0.000123456",
        unknown_reserved_usd="0.001234567",
        usage_version=1,
    )

    restored = pb.Usage.FromString(
        usage.SerializeToString(),
    )

    assert restored.cost_usd == "0.000123456"

    assert restored.unknown_reserved_usd == "0.001234567"


def test_usage_large_token_count():
    """Проверяет сохранение больших значений uint64."""
    usage = pb.Usage(
        tokens_in=2**53 + 1,
    )

    restored = pb.Usage.FromString(
        usage.SerializeToString(),
    )

    assert restored.tokens_in == 2**53 + 1


def test_usage_json_int64_representation():
    """Проверяет JSON-представление больших целых чисел."""
    usage = pb.Usage(
        tokens_in=2**53 + 1,
        usage_version=1,
    )

    result = MessageToDict(
        usage,
        preserving_proto_field_name=True,
    )

    assert result["tokens_in"] == str(2**53 + 1)

    assert result["usage_version"] == "1"


def test_run_event_serialization():
    """Проверяет сериализацию события исследования."""
    timestamp = Timestamp(
        seconds=1_800_000_000,
    )

    event = pb.RunEvent(
        run_id="run-1",
        seq=42,
        type="run_progress",
        payload_json='{"stage":"collecting_data"}',
        created_at=timestamp,
    )

    restored = pb.RunEvent.FromString(
        event.SerializeToString(),
    )

    assert restored == event

    assert restored.seq == 42


def test_watch_run_default_cursor():
    """Проверяет начальное значение cursor."""
    request = pb.WatchRunRequest()

    assert request.after_seq == 0


def test_watch_run_cursor_round_trip():
    """Проверяет сериализацию большого cursor."""
    request = pb.WatchRunRequest(
        run_id="run-1",
        tenant_id="125",
        user_id="408",
        after_seq=2**40,
    )

    restored = pb.WatchRunRequest.FromString(
        request.SerializeToString(),
    )

    assert restored.after_seq == 2**40


@pytest.mark.parametrize(
    "message_class",
    [
        pb.GetRunRequest,
        pb.CancelRunRequest,
        pb.WatchRunRequest,
    ],
)
def test_run_requests_include_identity(message_class):
    """Проверяет наличие tenant и user identity."""
    fields = message_class.DESCRIPTOR.fields_by_name

    assert "run_id" in fields

    assert "tenant_id" in fields

    assert "user_id" in fields


def test_run_timestamp_presence():
    """Проверяет наличие deadline и срока хранения."""
    run = pb.ResearchRun()

    assert not run.HasField("deadline_at")

    assert not run.HasField("expires_at")

    run.deadline_at.seconds = 1_800_000_000

    assert run.HasField("deadline_at")


def test_existing_start_request_wire_format():
    """Проверяет чтение ранее существовавшего wire format."""
    # Поля request_id, query, tenant_id, user_id и пустой Limits.
    legacy_payload = b"\x0a\x01r\x12\x01q\x1a\x011\x22\x012\x2a\x00"

    request = pb.StartResearchRequest.FromString(
        legacy_payload,
    )

    assert request.request_id == "r"

    assert request.query == "q"

    assert request.tenant_id == "1"

    assert request.user_id == "2"

    assert request.HasField("limits")

    assert not request.limits.HasField("max_cost_usd")

    assert request.SerializeToString() == legacy_payload
