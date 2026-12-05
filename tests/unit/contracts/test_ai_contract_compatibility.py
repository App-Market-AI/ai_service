import pytest
from ai.v1 import ai_service_pb2
from google.protobuf.descriptor import FieldDescriptor as FD

pytestmark = pytest.mark.contract


# Публичные номера и типы полей protobuf.
# Новые поля можно добавлять, но существующие поля
# нельзя удалять, перенумеровывать или менять их типы.
FIELD_CONTRACTS = {
    "Limits": (
        ("max_cost_usd", 1, FD.TYPE_STRING),
        ("max_tool_calls", 2, FD.TYPE_UINT32),
        ("deadline_seconds", 3, FD.TYPE_UINT32),
        ("max_total_tokens", 4, FD.TYPE_UINT64),
    ),
    "DateRange": (
        ("date_from", 1, FD.TYPE_STRING),
        ("date_to", 2, FD.TYPE_STRING),
    ),
    "Citation": (
        ("evidence_id", 1, FD.TYPE_STRING),
        ("app_id", 2, FD.TYPE_STRING),
        ("review_id", 3, FD.TYPE_STRING),
        ("version", 4, FD.TYPE_STRING),
        ("quote", 5, FD.TYPE_STRING),
        ("source_deleted", 6, FD.TYPE_BOOL),
    ),
    "Metric": (
        ("name", 1, FD.TYPE_STRING),
        ("value", 2, FD.TYPE_STRING),
        ("unit", 3, FD.TYPE_STRING),
        ("data_version", 4, FD.TYPE_STRING),
        ("metric_id", 5, FD.TYPE_STRING),
        ("app_id", 6, FD.TYPE_STRING),
        ("country", 7, FD.TYPE_STRING),
        ("language", 8, FD.TYPE_STRING),
        ("period", 9, FD.TYPE_MESSAGE),
        ("source_rpc", 10, FD.TYPE_STRING),
        ("snapshot_id", 11, FD.TYPE_STRING),
        ("observed_at", 12, FD.TYPE_MESSAGE),
    ),
    "Claim": (
        ("claim_id", 1, FD.TYPE_STRING),
        ("text", 2, FD.TYPE_STRING),
        ("evidence_ids", 3, FD.TYPE_STRING),
        ("metric_ids", 4, FD.TYPE_STRING),
    ),
    "Answer": (
        ("text", 1, FD.TYPE_STRING),
        ("citations", 2, FD.TYPE_MESSAGE),
        ("period", 3, FD.TYPE_MESSAGE),
        ("limitations", 4, FD.TYPE_STRING),
        ("metrics", 5, FD.TYPE_MESSAGE),
        ("claims", 6, FD.TYPE_MESSAGE),
        ("clarification_questions", 7, FD.TYPE_STRING),
        ("requested_period", 8, FD.TYPE_MESSAGE),
    ),
    "Usage": (
        ("tokens_in", 1, FD.TYPE_UINT64),
        ("tokens_out", 2, FD.TYPE_UINT64),
        ("cost_usd", 3, FD.TYPE_STRING),
        ("llm_calls", 4, FD.TYPE_UINT32),
        ("tool_calls", 5, FD.TYPE_UINT32),
        ("unknown_reserved_usd", 6, FD.TYPE_STRING),
        ("estimated", 7, FD.TYPE_BOOL),
        ("usage_version", 8, FD.TYPE_UINT64),
        ("unknown_reserved_tokens", 9, FD.TYPE_UINT64),
    ),
    "ResearchRun": (
        ("run_id", 1, FD.TYPE_STRING),
        ("status", 2, FD.TYPE_ENUM),
        ("result_kind", 3, FD.TYPE_ENUM),
        ("error_code", 4, FD.TYPE_STRING),
        ("answer", 5, FD.TYPE_MESSAGE),
        ("warnings", 6, FD.TYPE_STRING),
        ("usage", 7, FD.TYPE_MESSAGE),
        ("event_seq", 8, FD.TYPE_INT64),
        ("cancel_requested", 9, FD.TYPE_BOOL),
        ("deadline_at", 10, FD.TYPE_MESSAGE),
        ("expires_at", 11, FD.TYPE_MESSAGE),
    ),
    "RunEvent": (
        ("run_id", 1, FD.TYPE_STRING),
        ("seq", 2, FD.TYPE_INT64),
        ("type", 3, FD.TYPE_STRING),
        ("payload_json", 4, FD.TYPE_STRING),
        ("created_at", 5, FD.TYPE_MESSAGE),
    ),
    "StartResearchRequest": (
        ("request_id", 1, FD.TYPE_STRING),
        ("query", 2, FD.TYPE_STRING),
        ("tenant_id", 3, FD.TYPE_STRING),
        ("user_id", 4, FD.TYPE_STRING),
        ("limits", 5, FD.TYPE_MESSAGE),
    ),
    "StartResearchResponse": (
        ("run_id", 1, FD.TYPE_STRING),
        ("status", 2, FD.TYPE_ENUM),
    ),
    "GetRunRequest": (
        ("run_id", 1, FD.TYPE_STRING),
        ("tenant_id", 2, FD.TYPE_STRING),
        ("user_id", 3, FD.TYPE_STRING),
    ),
    "GetRunResponse": (("run", 1, FD.TYPE_MESSAGE),),
    "CancelRunRequest": (
        ("run_id", 1, FD.TYPE_STRING),
        ("tenant_id", 2, FD.TYPE_STRING),
        ("user_id", 3, FD.TYPE_STRING),
    ),
    "CancelRunResponse": (
        ("status", 1, FD.TYPE_ENUM),
        ("cancel_requested", 2, FD.TYPE_BOOL),
    ),
    "WatchRunRequest": (
        ("run_id", 1, FD.TYPE_STRING),
        ("after_seq", 2, FD.TYPE_INT64),
        ("tenant_id", 3, FD.TYPE_STRING),
        ("user_id", 4, FD.TYPE_STRING),
    ),
}


FIELD_CASES = [
    (message_name, field_name, number, field_type)
    for message_name, fields in FIELD_CONTRACTS.items()
    for field_name, number, field_type in fields
]


@pytest.mark.parametrize(
    ("message_name", "field_name", "number", "field_type"),
    FIELD_CASES,
)
def test_public_field_contract(
    message_name,
    field_name,
    number,
    field_type,
):
    """Защищает публичные protobuf-поля от несовместимых изменений."""
    message = ai_service_pb2.DESCRIPTOR.message_types_by_name[message_name]

    field = message.fields_by_name[field_name]

    assert field.number == number
    assert field.type == field_type


@pytest.mark.parametrize(
    ("message_name", "field_name"),
    [
        ("ResearchRun", "deadline_at"),
        ("ResearchRun", "expires_at"),
        ("RunEvent", "created_at"),
        ("Metric", "observed_at"),
    ],
)
def test_timestamp_message_type(
    message_name,
    field_name,
):
    """Проверяет использование настоящего Protobuf Timestamp."""
    message = ai_service_pb2.DESCRIPTOR.message_types_by_name[message_name]

    field = message.fields_by_name[field_name]

    assert field.message_type.full_name == ("google.protobuf.Timestamp")

    assert field.has_presence
    assert not field.is_repeated


@pytest.mark.parametrize(
    ("message_name", "field_name", "expected_type"),
    [
        ("StartResearchRequest", "limits", "ai.v1.Limits"),
        ("GetRunResponse", "run", "ai.v1.ResearchRun"),
        ("ResearchRun", "answer", "ai.v1.Answer"),
        ("ResearchRun", "usage", "ai.v1.Usage"),
        ("Answer", "period", "ai.v1.DateRange"),
        ("Answer", "requested_period", "ai.v1.DateRange"),
        ("Answer", "citations", "ai.v1.Citation"),
        ("Answer", "metrics", "ai.v1.Metric"),
        ("Answer", "claims", "ai.v1.Claim"),
        ("Metric", "period", "ai.v1.DateRange"),
    ],
)
def test_nested_message_type(
    message_name,
    field_name,
    expected_type,
):
    """Проверяет сохранение типов вложенных сообщений."""
    field = ai_service_pb2.DESCRIPTOR.message_types_by_name[
        message_name
    ].fields_by_name[field_name]

    assert field.message_type.full_name == expected_type


@pytest.mark.parametrize(
    ("message_name", "field_name", "expected_type"),
    [
        ("ResearchRun", "status", "ai.v1.RunStatus"),
        ("ResearchRun", "result_kind", "ai.v1.ResultKind"),
        ("StartResearchResponse", "status", "ai.v1.RunStatus"),
        ("CancelRunResponse", "status", "ai.v1.RunStatus"),
    ],
)
def test_enum_field_type(
    message_name,
    field_name,
    expected_type,
):
    """Проверяет совместимость типов публичных enum."""
    field = ai_service_pb2.DESCRIPTOR.message_types_by_name[
        message_name
    ].fields_by_name[field_name]

    assert field.enum_type.full_name == expected_type


REPEATED_FIELDS = {
    ("Answer", "citations"),
    ("Answer", "metrics"),
    ("Answer", "claims"),
    ("Answer", "limitations"),
    ("Answer", "clarification_questions"),
    ("ResearchRun", "warnings"),
    ("Claim", "evidence_ids"),
    ("Claim", "metric_ids"),
}


@pytest.mark.parametrize(
    ("message_name", "field_name", "number", "field_type"),
    FIELD_CASES,
)
def test_field_cardinality(
    message_name,
    field_name,
    number,
    field_type,
):
    """Защищает singular и repeated поля контракта."""
    field = ai_service_pb2.DESCRIPTOR.message_types_by_name[
        message_name
    ].fields_by_name[field_name]

    expected = (
        message_name,
        field_name,
    ) in REPEATED_FIELDS

    assert field.is_repeated == expected


@pytest.mark.parametrize(
    ("message_name", "field_name"),
    [
        ("Limits", "max_cost_usd"),
        ("Limits", "max_tool_calls"),
        ("Limits", "deadline_seconds"),
        ("Limits", "max_total_tokens"),
        ("ResearchRun", "error_code"),
        ("Metric", "country"),
        ("Metric", "language"),
        ("Metric", "snapshot_id"),
    ],
)
def test_optional_scalar_presence(
    message_name,
    field_name,
):
    """Проверяет различие отсутствующего и явного значения."""
    message_class = getattr(
        ai_service_pb2,
        message_name,
    )

    message = message_class()

    assert not message.HasField(field_name)

    default_value = getattr(
        message,
        field_name,
    )

    setattr(
        message,
        field_name,
        default_value,
    )

    assert message.HasField(field_name)

    message.ClearField(field_name)

    assert not message.HasField(field_name)


def test_watch_run_is_only_server_streaming_rpc():
    """Проверяет типы взаимодействия всех публичных RPC."""
    service = ai_service_pb2.DESCRIPTOR.services_by_name["AIService"]

    assert not any(method.client_streaming for method in service.methods)

    streaming_methods = {
        method.name for method in service.methods if method.server_streaming
    }

    assert streaming_methods == {"WatchRun"}
