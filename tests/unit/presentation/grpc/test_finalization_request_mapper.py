from uuid import UUID, uuid4

import pytest
from ai.v1 import (
    ai_execution_pb2,
    ai_service_pb2,
)

from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    FailResearchDTO,
)
from src.domain.research.enums import (
    ResearchErrorCode,
    ResultKind,
)
from src.domain.research.errors import InvalidArgumentError
from src.presentation.grpc.mappers.finalization_request import (
    FinalizationRequestMapper,
)


@pytest.fixture
def finalization_context():
    """Создаёт корректный protobuf-контекст финализации."""
    return ai_execution_pb2.ResearchFinalizationContext(
        worker_id="worker-01",
        run_id=str(uuid4()),
        tenant_id="125",
        fence=1,
        finalization_request_id=str(
            uuid4(),
        ),
    )


@pytest.fixture
def complete_request(
    finalization_context,
):
    """Создаёт корректный запрос CompleteResearch."""
    return ai_execution_pb2.CompleteResearchRequest(
        context=finalization_context,
        result_kind=ai_service_pb2.FULL,
        result_json='{"answer":"Research completed"}',
        result_schema_version=1,
        warnings=[
            "PARTIAL_EVIDENCE",
        ],
    )


@pytest.fixture
def fail_request(
    finalization_context,
):
    """Создаёт корректный запрос FailResearch."""
    return ai_execution_pb2.FailResearchRequest(
        context=finalization_context,
        error_code=ResearchErrorCode.INTERNAL_ERROR.value,
    )


def test_map_complete_research(
    complete_request,
):
    """Преобразует корректный запрос успешной финализации."""
    result = FinalizationRequestMapper.map_complete_research(
        complete_request,
    )

    assert isinstance(
        result,
        CompleteResearchDTO,
    )

    assert result.context.worker_id == (complete_request.context.worker_id)

    assert result.context.run_id == UUID(
        complete_request.context.run_id,
    )

    assert result.context.tenant_id == 125

    assert result.context.fence == 1

    assert result.context.finalization_request_id == UUID(
        complete_request.context.finalization_request_id,
    )

    assert result.result_kind == ResultKind.FULL

    assert result.result_json == ('{"answer":"Research completed"}')

    assert result.result_schema_version == 1

    assert result.warnings == ("PARTIAL_EVIDENCE",)


def test_map_fail_research(
    fail_request,
):
    """Преобразует корректный запрос финализации с ошибкой."""
    result = FinalizationRequestMapper.map_fail_research(
        fail_request,
    )

    assert isinstance(
        result,
        FailResearchDTO,
    )

    assert result.context.worker_id == (fail_request.context.worker_id)

    assert result.context.run_id == UUID(
        fail_request.context.run_id,
    )

    assert result.context.tenant_id == 125

    assert result.context.fence == 1

    assert result.context.finalization_request_id == UUID(
        fail_request.context.finalization_request_id,
    )

    assert result.error_code == (ResearchErrorCode.INTERNAL_ERROR)


@pytest.mark.parametrize(
    ("proto_kind", "domain_kind"),
    [
        (
            ai_service_pb2.FULL,
            ResultKind.FULL,
        ),
        (
            ai_service_pb2.PARTIAL,
            ResultKind.PARTIAL,
        ),
        (
            ai_service_pb2.NO_DATA,
            ResultKind.NO_DATA,
        ),
        (
            ai_service_pb2.OUT_OF_SCOPE,
            ResultKind.OUT_OF_SCOPE,
        ),
        (
            ai_service_pb2.CLARIFY,
            ResultKind.CLARIFY,
        ),
    ],
)
def test_map_all_result_kinds(
    complete_request,
    proto_kind,
    domain_kind,
):
    """Поддерживает все допустимые типы результата."""
    complete_request.result_kind = proto_kind

    result = FinalizationRequestMapper.map_complete_research(
        complete_request,
    )

    assert result.result_kind == domain_kind


@pytest.mark.parametrize(
    "result_kind",
    [
        0,
        999,
        -1,
    ],
)
def test_reject_invalid_result_kind(
    complete_request,
    result_kind,
):
    """Отклоняет неизвестный или незаданный тип результата."""
    complete_request.result_kind = result_kind

    with pytest.raises(
        InvalidArgumentError,
        match="Invalid complete research request",
    ):
        FinalizationRequestMapper.map_complete_research(
            complete_request,
        )


def test_reject_complete_without_context(
    complete_request,
):
    """Отклоняет CompleteResearch без контекста."""
    complete_request.ClearField(
        "context",
    )

    assert not complete_request.HasField(
        "context",
    )

    with pytest.raises(
        InvalidArgumentError,
    ):
        FinalizationRequestMapper.map_complete_research(
            complete_request,
        )


def test_reject_fail_without_context(
    fail_request,
):
    """Отклоняет FailResearch без контекста."""
    fail_request.ClearField(
        "context",
    )

    assert not fail_request.HasField(
        "context",
    )

    with pytest.raises(
        InvalidArgumentError,
    ):
        FinalizationRequestMapper.map_fail_research(
            fail_request,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (
            "worker_id",
            "",
        ),
        (
            "worker_id",
            "worker\n01",
        ),
        (
            "run_id",
            "",
        ),
        (
            "run_id",
            "invalid-uuid",
        ),
        (
            "run_id",
            str(UUID(int=0)),
        ),
        (
            "finalization_request_id",
            "",
        ),
        (
            "finalization_request_id",
            "invalid-uuid",
        ),
        (
            "finalization_request_id",
            str(UUID(int=0)),
        ),
        (
            "fence",
            0,
        ),
        (
            "fence",
            -1,
        ),
    ],
)
def test_reject_invalid_complete_context(
    complete_request,
    field,
    value,
):
    """Отклоняет некорректный контекст CompleteResearch."""
    setattr(
        complete_request.context,
        field,
        value,
    )

    with pytest.raises(
        InvalidArgumentError,
    ):
        FinalizationRequestMapper.map_complete_research(
            complete_request,
        )


@pytest.mark.parametrize(
    "tenant_id",
    [
        "",
        "0",
        "-1",
        "+125",
        "125.0",
        "tenant",
        " 125",
        "125 ",
        "１２５",
        "١٢٥",
        "9223372036854775808",
        "10000000000000000000",
    ],
)
def test_reject_invalid_tenant_id(
    complete_request,
    tenant_id,
):
    """Отклоняет некорректный идентификатор tenant."""
    complete_request.context.tenant_id = tenant_id

    with pytest.raises(
        InvalidArgumentError,
    ):
        FinalizationRequestMapper.map_complete_research(
            complete_request,
        )


@pytest.mark.parametrize(
    "tenant_id",
    [
        1,
        125,
        2**63 - 1,
    ],
)
def test_accept_valid_tenant_id(
    complete_request,
    tenant_id,
):
    """Поддерживает допустимый диапазон PostgreSQL BIGINT."""
    complete_request.context.tenant_id = str(
        tenant_id,
    )

    result = FinalizationRequestMapper.map_complete_research(
        complete_request,
    )

    assert result.context.tenant_id == tenant_id


@pytest.mark.parametrize(
    "result_json",
    [
        "",
        "{",
        "null",
        "true",
        "123",
        "[]",
        '"text"',
        '{"value":NaN}',
        '{"value":Infinity}',
    ],
)
def test_reject_invalid_result_json(
    complete_request,
    result_json,
):
    """Отклоняет некорректный JSON результата."""
    complete_request.result_json = result_json

    with pytest.raises(
        InvalidArgumentError,
    ):
        FinalizationRequestMapper.map_complete_research(
            complete_request,
        )


def test_reject_missing_result_schema_version(
    complete_request,
):
    """Отклоняет запрос без версии схемы результата."""
    complete_request.result_schema_version = 0

    with pytest.raises(
        InvalidArgumentError,
    ):
        FinalizationRequestMapper.map_complete_research(
            complete_request,
        )


def test_preserves_maximum_result_schema_version(
    complete_request,
):
    """Поддерживает верхнюю границу protobuf uint32."""
    complete_request.result_schema_version = 2**32 - 1

    result = FinalizationRequestMapper.map_complete_research(
        complete_request,
    )

    assert result.result_schema_version == (2**32 - 1)


def test_map_complete_without_warnings(
    complete_request,
):
    """Преобразует результат без предупреждений."""
    complete_request.ClearField(
        "warnings",
    )

    result = FinalizationRequestMapper.map_complete_research(
        complete_request,
    )

    assert result.warnings == ()


@pytest.mark.parametrize(
    "error_code",
    [
        ResearchErrorCode.BUDGET_EXHAUSTED,
        ResearchErrorCode.TOOL_LIMIT_EXHAUSTED,
        ResearchErrorCode.ANALYTICS_UNAVAILABLE,
        ResearchErrorCode.LLM_UNAVAILABLE,
        ResearchErrorCode.LLM_OUTCOME_UNKNOWN,
        ResearchErrorCode.WORKER_LOST,
        ResearchErrorCode.REVIEWER_REJECTED,
        ResearchErrorCode.INTERNAL_ERROR,
    ],
)
def test_map_valid_error_codes(
    fail_request,
    error_code,
):
    """Поддерживает допустимые доменные коды ошибок."""
    fail_request.error_code = error_code.value

    result = FinalizationRequestMapper.map_fail_research(
        fail_request,
    )

    assert result.error_code == error_code


@pytest.mark.parametrize(
    "error_code",
    [
        "",
        "UNKNOWN_ERROR",
        "INTERNAL_ERROR",
        "arbitrary_error",
        ResearchErrorCode.DEADLINE_EXCEEDED.value,
    ],
)
def test_reject_invalid_error_codes(
    fail_request,
    error_code,
):
    """Отклоняет неизвестные и запрещённые коды ошибок."""
    fail_request.error_code = error_code

    with pytest.raises(
        InvalidArgumentError,
        match="Invalid fail research request",
    ):
        FinalizationRequestMapper.map_fail_research(
            fail_request,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (
            "worker_id",
            "",
        ),
        (
            "run_id",
            "invalid-uuid",
        ),
        (
            "tenant_id",
            "0",
        ),
        (
            "fence",
            0,
        ),
        (
            "finalization_request_id",
            "invalid-uuid",
        ),
    ],
)
def test_reject_invalid_fail_context(
    fail_request,
    field,
    value,
):
    """Отклоняет некорректный контекст FailResearch."""
    setattr(
        fail_request.context,
        field,
        value,
    )

    with pytest.raises(
        InvalidArgumentError,
    ):
        FinalizationRequestMapper.map_fail_research(
            fail_request,
        )


def test_complete_research_preserves_serialized_request(
    complete_request,
):
    """Не изменяет исходное protobuf-сообщение."""
    before = complete_request.SerializeToString(
        deterministic=True,
    )

    FinalizationRequestMapper.map_complete_research(
        complete_request,
    )

    after = complete_request.SerializeToString(
        deterministic=True,
    )

    assert after == before


def test_fail_research_preserves_serialized_request(
    fail_request,
):
    """Не изменяет исходную команду FailResearch."""
    before = fail_request.SerializeToString(
        deterministic=True,
    )

    FinalizationRequestMapper.map_fail_research(
        fail_request,
    )

    after = fail_request.SerializeToString(
        deterministic=True,
    )

    assert after == before


def test_complete_research_dto_is_deterministic(
    complete_request,
):
    """Формирует одинаковые DTO для повторной команды."""
    first = FinalizationRequestMapper.map_complete_research(
        complete_request,
    )

    second = FinalizationRequestMapper.map_complete_research(
        complete_request,
    )

    assert first == second


def test_fail_research_dto_is_deterministic(
    fail_request,
):
    """Сохраняет идентичность повторной команды FailResearch."""
    first = FinalizationRequestMapper.map_fail_research(
        fail_request,
    )

    second = FinalizationRequestMapper.map_fail_research(
        fail_request,
    )

    assert first == second
