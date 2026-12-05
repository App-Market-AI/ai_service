import json
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from src.application.schemas.research_request import (
    CancelRunDTO,
    GetRunDTO,
    StartResearchDTO,
    WatchRunDTO,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import ResearchLimits
from src.domain.research.validation import (
    MAX_INT64,
    ResearchValidationError,
)


@pytest.fixture
def identity():
    """Создаёт тестовую identity."""
    return ResearchIdentity(
        tenant_id=125,
        user_id=408,
    )


@pytest.fixture
def research_request(identity):
    """Создаёт корректный запрос исследования."""
    return StartResearchDTO(
        request_id=uuid4(),
        identity=identity,
        query="Analyze Spotify",
        limits=ResearchLimits(
            max_cost_usd=Decimal("0.05"),
        ),
    )


def test_start_research_request(research_request):
    """Проверяет создание валидного DTO."""
    assert research_request.query == "Analyze Spotify"
    assert research_request.identity.tenant_id == 125
    assert research_request.identity.user_id == 408


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (" Analyze Spotify ", "Analyze Spotify"),
        ("\nAnalyze Spotify\n", "Analyze Spotify"),
        ("\tAnalyze Spotify\t", "Analyze Spotify"),
        ("Проанализируй Spotify", "Проанализируй Spotify"),
        ("分析 Spotify", "分析 Spotify"),
        ("Analyze  Spotify", "Analyze  Spotify"),
    ],
)
def test_query_normalization(
    research_request,
    query,
    expected,
):
    """Проверяет нормализацию без изменения смысла запроса."""
    request = replace(
        research_request,
        query=query,
    )

    assert request.query == expected


@pytest.mark.parametrize(
    "query",
    [
        "",
        " ",
        "\t",
        "\n",
        " \n\t ",
        "a" * 10_001,
        " " * 10_001,
        "Spotify\x00",
        "\ud800",
    ],
)
def test_invalid_query(
    research_request,
    query,
):
    """Проверяет отклонение некорректного запроса."""
    with pytest.raises(ResearchValidationError):
        replace(
            research_request,
            query=query,
        )


def test_maximum_query_length(research_request):
    """Проверяет граничную длину запроса."""
    request = replace(
        research_request,
        query="a" * 10_000,
    )

    assert len(request.query) == 10_000


def test_request_is_immutable(research_request):
    """Проверяет неизменяемость DTO."""
    with pytest.raises(FrozenInstanceError):
        research_request.query = "Changed query"


def test_nil_request_id(research_request):
    """Проверяет запрет нулевого request_id."""
    with pytest.raises(ResearchValidationError):
        replace(
            research_request,
            request_id=UUID(int=0),
        )


def test_payload_hash_size(research_request):
    """Проверяет бинарный размер SHA-256."""
    assert len(research_request.payload_hash()) == 32

    assert len(research_request.payload_hash_hex()) == 64


def test_payload_hash_stability(research_request):
    """Проверяет повторяемость hash."""
    assert research_request.payload_hash() == research_request.payload_hash()


def test_equivalent_query_hash(research_request):
    """Проверяет эквивалентность нормализованных запросов."""
    second = replace(
        research_request,
        query="  Analyze Spotify  ",
    )

    assert research_request.payload_hash() == second.payload_hash()


def test_equivalent_decimal_hash(research_request):
    """Проверяет эквивалентность Decimal-представлений."""
    second = replace(
        research_request,
        limits=ResearchLimits(
            max_cost_usd=Decimal("0.050000"),
        ),
    )

    assert research_request.payload_hash() == second.payload_hash()


def test_different_query_changes_hash(research_request):
    """Проверяет изменение hash при изменении query."""
    second = replace(
        research_request,
        query="Analyze YouTube Music",
    )

    assert research_request.payload_hash() != second.payload_hash()


def test_query_case_preserved(research_request):
    """Проверяет сохранение регистра исходного запроса."""
    second = replace(
        research_request,
        query="analyze spotify",
    )

    assert research_request.payload_hash() != second.payload_hash()


def test_different_user_changes_hash(research_request):
    """Проверяет включение user identity в payload."""
    second = replace(
        research_request,
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=999,
        ),
    )

    assert research_request.payload_hash() != second.payload_hash()


def test_different_tenant_changes_hash(research_request):
    """Проверяет включение tenant identity в payload."""
    second = replace(
        research_request,
        identity=ResearchIdentity(
            tenant_id=999,
            user_id=408,
        ),
    )

    assert research_request.payload_hash() != second.payload_hash()


def test_request_id_not_in_payload_hash(research_request):
    """Проверяет отделение idempotency key от payload."""
    second = replace(
        research_request,
        request_id=uuid4(),
    )

    assert research_request.payload_hash() == second.payload_hash()


def test_zero_limit_differs_from_absent(research_request):
    """Проверяет различие нулевого и отсутствующего лимита."""
    first = replace(
        research_request,
        limits=ResearchLimits(),
    )

    second = replace(
        research_request,
        limits=ResearchLimits(
            max_tool_calls=0,
        ),
    )

    assert first.payload_hash() != second.payload_hash()


def test_canonical_payload(research_request):
    """Проверяет содержимое канонического payload."""
    payload = json.loads(research_request.canonical_payload())

    assert payload == {
        "schema_version": 1,
        "tenant_id": "125",
        "user_id": "408",
        "query": "Analyze Spotify",
        "limits": {
            "max_cost_usd": "0.05",
            "max_tool_calls": None,
            "deadline_seconds": None,
            "max_total_tokens": None,
        },
    }


def test_canonical_payload_exact_bytes(research_request):
    """Защищает сериализацию от случайных изменений."""
    expected = (
        b'{"limits":{"deadline_seconds":null,'
        b'"max_cost_usd":"0.05",'
        b'"max_tool_calls":null,'
        b'"max_total_tokens":null},'
        b'"query":"Analyze Spotify",'
        b'"schema_version":1,'
        b'"tenant_id":"125",'
        b'"user_id":"408"}'
    )

    assert research_request.canonical_payload() == expected


@pytest.mark.parametrize(
    "dto_class",
    [
        GetRunDTO,
        CancelRunDTO,
        WatchRunDTO,
    ],
)
def test_run_request(dto_class, identity):
    """Проверяет создание DTO существующего исследования."""
    run_id = uuid4()

    request = dto_class(
        run_id=run_id,
        identity=identity,
    )

    assert request.run_id == run_id
    assert request.identity == identity


@pytest.mark.parametrize(
    "dto_class",
    [
        GetRunDTO,
        CancelRunDTO,
        WatchRunDTO,
    ],
)
def test_invalid_run_id(dto_class, identity):
    """Проверяет запрет nil run_id."""
    with pytest.raises(ResearchValidationError):
        dto_class(
            run_id=UUID(int=0),
            identity=identity,
        )


@pytest.mark.parametrize(
    "after_seq",
    [0, 1, 100, MAX_INT64],
)
def test_valid_cursor(identity, after_seq):
    """Проверяет допустимый cursor."""
    dto = WatchRunDTO(
        run_id=uuid4(),
        identity=identity,
        after_seq=after_seq,
    )

    assert dto.after_seq == after_seq


@pytest.mark.parametrize(
    "after_seq",
    [-1, MAX_INT64 + 1, True],
)
def test_invalid_cursor(identity, after_seq):
    """Проверяет отклонение некорректного cursor."""
    with pytest.raises(ResearchValidationError):
        WatchRunDTO(
            run_id=uuid4(),
            identity=identity,
            after_seq=after_seq,
        )
