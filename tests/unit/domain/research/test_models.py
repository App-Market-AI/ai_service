from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
    ResultKind,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import (
    EffectiveLimits,
    ResearchLimits,
)
from src.domain.research.models import (
    ResearchBudget,
    ResearchLease,
    ResearchRequest,
    ResearchResult,
    ResearchUsage,
    ResourceReservation,
)
from src.domain.research.policies import ResearchLifecyclePolicy


@pytest.fixture
def limits():
    """Создаёт ограничения исследования."""
    return EffectiveLimits(
        max_cost_usd=Decimal("0.05"),
        max_tool_calls=20,
        deadline_seconds=120,
        max_total_tokens=50_000,
        max_llm_calls=10,
    )


@pytest.fixture
def research_request(limits):
    """Создаёт принятый запрос исследования."""
    return ResearchRequest(
        request_id=uuid4(),
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
        query="Analyze Spotify",
        requested_limits=ResearchLimits(
            max_cost_usd=Decimal("0.05"),
        ),
        effective_limits=limits,
        payload_hash=b"x" * 32,
    )


@pytest.fixture
def now():
    """Возвращает фиксированное время."""
    return datetime(
        2026,
        12,
        4,
        12,
        0,
        tzinfo=UTC,
    )


@pytest.fixture
def run(research_request, now):
    """Создаёт начальное доменное исследование."""
    return ResearchLifecyclePolicy.create(
        run_id=uuid4(),
        request=research_request,
        now=now,
        graph_version="1",
        state_schema_version=1,
        model_policy_version="1",
    )


def test_initial_run(run):
    """Проверяет начальное состояние исследования."""
    assert run.status == ResearchStatus.ACCEPTED
    assert run.tenant_id == 125
    assert run.user_id == 408
    assert run.attempt == 0
    assert run.fence == 0
    assert run.lease is None
    assert run.event_seq == 1
    assert run.result is None
    assert run.finished_at is None


@pytest.mark.parametrize(
    "field_name",
    [
        "run_id",
        "request",
        "budget",
        "status",
        "fence",
        "deadline_at",
    ],
)
def test_run_immutable(run, field_name):
    """Проверяет неизменяемость snapshot исследования."""
    with pytest.raises(FrozenInstanceError):
        setattr(run, field_name, None)


@pytest.mark.parametrize(
    "payload_hash",
    [
        b"",
        b"a",
        b"a" * 31,
        b"a" * 33,
        "a" * 32,
    ],
)
def test_invalid_payload_hash(
    research_request,
    payload_hash,
):
    """Проверяет бинарный формат SHA-256."""
    with pytest.raises(ValueError):
        replace(
            research_request,
            payload_hash=payload_hash,
        )


def test_running_requires_lease(run):
    """Проверяет обязательность lease для RUNNING."""
    with pytest.raises(ValueError):
        replace(
            run,
            status=ResearchStatus.RUNNING,
        )


def test_accepted_cannot_have_lease(run, now):
    """Проверяет запрет lease у ACCEPTED."""
    with pytest.raises(ValueError):
        replace(
            run,
            lease=ResearchLease(
                worker_id="worker-01",
                fence=1,
                expires_at=now,
            ),
        )


def test_terminal_requires_result(run):
    """Проверяет обязательность терминального результата."""
    with pytest.raises(ValueError):
        replace(
            run,
            status=ResearchStatus.SUCCEEDED,
        )


def test_naive_datetime_rejected(run):
    """Проверяет запрет datetime без timezone."""
    with pytest.raises(ValueError):
        replace(
            run,
            created_at=datetime(2026, 12, 4),
        )


def test_budget_limits_mismatch(run, limits):
    """Проверяет неизменность effective limits."""
    different_limits = replace(
        limits,
        max_cost_usd=Decimal("0.10"),
    )

    with pytest.raises(ValueError):
        replace(
            run,
            budget=ResearchBudget(
                limits=different_limits,
            ),
        )


@pytest.mark.parametrize(
    "kind",
    list(ResultKind),
)
def test_successful_result(kind):
    """Проверяет допустимые виды успешного результата."""
    result = ResearchResult(
        status=ResearchStatus.SUCCEEDED,
        result_kind=kind,
        answer_json='{"text":"Research answer"}',
    )

    assert result.result_kind == kind


def test_failed_result():
    """Проверяет результат завершения с ошибкой."""
    result = ResearchResult(
        status=ResearchStatus.FAILED,
        error_code=ResearchErrorCode.INTERNAL_ERROR,
    )

    assert result.answer_json is None


def test_cancelled_result():
    """Проверяет результат отменённого исследования."""
    result = ResearchResult(
        status=ResearchStatus.CANCELLED,
    )

    assert result.result_kind is None
    assert result.error_code is None


@pytest.mark.parametrize(
    "status",
    [
        ResearchStatus.ACCEPTED,
        ResearchStatus.RUNNING,
        ResearchStatus.SUCCEEDED,
        ResearchStatus.FAILED,
    ],
)
def test_invalid_empty_result(status):
    """Проверяет недопустимый терминальный результат."""
    with pytest.raises(ValueError):
        ResearchResult(
            status=status,
        )


def test_initial_budget(limits):
    """Проверяет начальные доступные ресурсы."""
    budget = ResearchBudget(limits=limits)

    assert budget.available_cost_usd == Decimal("0.05")
    assert budget.available_tokens == 50_000
    assert budget.available_llm_calls == 10
    assert budget.available_tool_calls == 20


def test_available_budget_accounts_for_unknown(limits):
    """Проверяет учёт всех удерживаемых ресурсов."""
    budget = ResearchBudget(
        limits=limits,
        usage=ResearchUsage(
            cost_usd=Decimal("0.012"),
            tokens_in=1000,
            tokens_out=500,
            llm_calls=1,
        ),
        inflight=ResourceReservation(
            cost_usd=Decimal("0.008"),
            tokens=2000,
            llm_calls=1,
        ),
        unknown=ResourceReservation(
            cost_usd=Decimal("0.010"),
            tokens=3000,
            llm_calls=1,
        ),
    )

    assert budget.available_cost_usd == Decimal("0.020")
    assert budget.available_tokens == 43_500
    assert budget.available_llm_calls == 7


def test_exceeded_budget_requires_overrun(limits):
    """Проверяет обязательность признака overrun."""
    with pytest.raises(ValueError):
        ResearchBudget(
            limits=limits,
            usage=ResearchUsage(
                cost_usd=Decimal("0.06"),
            ),
        )


def test_overrun_preserves_actual_cost(limits):
    """Проверяет сохранение фактического превышения бюджета."""
    budget = ResearchBudget(
        limits=limits,
        usage=ResearchUsage(
            cost_usd=Decimal("0.06"),
        ),
        overrun=True,
    )

    assert budget.usage.cost_usd == Decimal("0.06")
    assert budget.available_cost_usd == Decimal(0)
    assert budget.is_exceeded
