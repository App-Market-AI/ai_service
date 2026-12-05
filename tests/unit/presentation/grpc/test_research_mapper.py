from decimal import Decimal
from uuid import uuid4

import pytest
from ai.v1 import ai_service_pb2

from src.domain.research.identity import ResearchIdentity
from src.domain.research.validation import (
    ResearchValidationError,
)
from src.presentation.grpc.interceptors.context import (
    RequestContext,
)
from src.presentation.grpc.mappers import (
    ResearchRequestMapper,
)


@pytest.fixture
def mapper():
    """Создаёт mapper protobuf-запросов."""
    return ResearchRequestMapper()


@pytest.fixture
def start_context():
    """Создаёт контекст StartResearch."""
    return RequestContext(
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
        rpc_method="/ai.v1.AIService/StartResearch",
        request_id=uuid4(),
    )


def test_map_start_research(
    mapper,
    start_context,
):
    """Проверяет преобразование protobuf в Application DTO."""
    request = ai_service_pb2.StartResearchRequest(
        request_id=str(start_context.request_id),
        tenant_id="125",
        user_id="408",
        query=" Analyze Spotify ",
        limits=ai_service_pb2.Limits(
            max_cost_usd="0.05",
            max_tool_calls=10,
            deadline_seconds=90,
            max_total_tokens=20_000,
        ),
    )

    dto = mapper.map_start_research(
        request,
        start_context,
    )

    assert dto.request_id == start_context.request_id
    assert dto.identity == start_context.identity
    assert dto.query == "Analyze Spotify"

    assert dto.limits.max_cost_usd == Decimal("0.05")
    assert dto.limits.max_tool_calls == 10
    assert dto.limits.deadline_seconds == 90
    assert dto.limits.max_total_tokens == 20_000


def test_missing_limits(mapper, start_context):
    """Проверяет сохранение отсутствующих Limits."""
    request = ai_service_pb2.StartResearchRequest(
        query="Analyze Spotify",
    )

    dto = mapper.map_start_research(
        request,
        start_context,
    )

    assert dto.limits.max_cost_usd is None
    assert dto.limits.max_tool_calls is None
    assert dto.limits.deadline_seconds is None
    assert dto.limits.max_total_tokens is None


def test_empty_limits_equals_missing(
    mapper,
    start_context,
):
    """Проверяет одинаковую семантику пустых Limits."""
    first = mapper.map_start_research(
        ai_service_pb2.StartResearchRequest(
            query="Analyze Spotify",
        ),
        start_context,
    )

    second = mapper.map_start_research(
        ai_service_pb2.StartResearchRequest(
            query="Analyze Spotify",
            limits=ai_service_pb2.Limits(),
        ),
        start_context,
    )

    assert first.payload_hash() == second.payload_hash()


def test_explicit_zero_limits(
    mapper,
    start_context,
):
    """Проверяет сохранение presence нулевых значений."""
    request = ai_service_pb2.StartResearchRequest(
        query="Analyze Spotify",
        limits=ai_service_pb2.Limits(
            max_cost_usd="0",
            max_tool_calls=0,
            max_total_tokens=0,
        ),
    )

    dto = mapper.map_start_research(
        request,
        start_context,
    )

    assert dto.limits.max_cost_usd == Decimal(0)
    assert dto.limits.max_tool_calls == 0
    assert dto.limits.max_total_tokens == 0

    assert dto.limits.deadline_seconds is None


@pytest.mark.parametrize(
    "cost",
    [
        "",
        "NaN",
        "Infinity",
        "-0.05",
        "1e-3",
        "0.0000000001",
    ],
)
def test_invalid_cost(
    mapper,
    start_context,
    cost,
):
    """Проверяет отклонение некорректного бюджета."""
    request = ai_service_pb2.StartResearchRequest(
        query="Analyze Spotify",
        limits=ai_service_pb2.Limits(
            max_cost_usd=cost,
        ),
    )

    with pytest.raises(ResearchValidationError):
        mapper.map_start_research(
            request,
            start_context,
        )


def test_zero_deadline(mapper, start_context):
    """Проверяет запрет нулевого deadline."""
    request = ai_service_pb2.StartResearchRequest(
        query="Analyze Spotify",
        limits=ai_service_pb2.Limits(
            deadline_seconds=0,
        ),
    )

    with pytest.raises(ResearchValidationError):
        mapper.map_start_research(
            request,
            start_context,
        )


def test_configurable_query_limit(start_context):
    """Проверяет ограничение query из конфигурации."""
    mapper = ResearchRequestMapper(
        max_query_length=100,
    )

    request = ai_service_pb2.StartResearchRequest(
        query="a" * 101,
    )

    with pytest.raises(ResearchValidationError):
        mapper.map_start_research(
            request,
            start_context,
        )


def test_mapper_uses_request_context(
    mapper,
    start_context,
):
    """Проверяет использование ранее проверенной identity."""
    request = ai_service_pb2.StartResearchRequest(
        query="Analyze Spotify",
        tenant_id="999",
        user_id="999",
    )

    dto = mapper.map_start_research(
        request,
        start_context,
    )

    assert dto.identity.tenant_id == 125
    assert dto.identity.user_id == 408


def test_missing_request_id_in_context(mapper):
    """Проверяет нарушение внутреннего контракта context."""
    context = RequestContext(
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
        rpc_method="/ai.v1.AIService/StartResearch",
    )

    with pytest.raises(RuntimeError):
        mapper.map_start_research(
            ai_service_pb2.StartResearchRequest(
                query="Analyze Spotify",
            ),
            context,
        )


def test_context_method_mismatch(
    mapper,
    start_context,
):
    """Проверяет запрет использования контекста другого RPC."""
    with pytest.raises(RuntimeError):
        mapper.map_get_run(
            ai_service_pb2.GetRunRequest(),
            start_context,
        )


@pytest.mark.parametrize(
    ("method_name", "mapper_name", "message_class"),
    [
        (
            "GetRun",
            "map_get_run",
            ai_service_pb2.GetRunRequest,
        ),
        (
            "CancelRun",
            "map_cancel_run",
            ai_service_pb2.CancelRunRequest,
        ),
        (
            "WatchRun",
            "map_watch_run",
            ai_service_pb2.WatchRunRequest,
        ),
    ],
)
def test_existing_run_mapping(
    mapper,
    method_name,
    mapper_name,
    message_class,
):
    """Проверяет mapping RPC существующего исследования."""
    run_id = uuid4()

    context = RequestContext(
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
        rpc_method=f"/ai.v1.AIService/{method_name}",
        run_id=run_id,
    )

    method = getattr(
        mapper,
        mapper_name,
    )

    dto = method(
        message_class(),
        context,
    )

    assert dto.run_id == run_id
    assert dto.identity == context.identity


def test_negative_watch_cursor(mapper):
    """Проверяет отклонение отрицательного cursor."""
    context = RequestContext(
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
        rpc_method="/ai.v1.AIService/WatchRun",
        run_id=uuid4(),
    )

    request = ai_service_pb2.WatchRunRequest(
        after_seq=-1,
    )

    with pytest.raises(ResearchValidationError):
        mapper.map_watch_run(
            request,
            context,
        )
