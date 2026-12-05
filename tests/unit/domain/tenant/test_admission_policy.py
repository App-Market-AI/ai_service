from dataclasses import replace
from decimal import Decimal

import pytest

from src.domain.research.limits import (
    LimitsPolicy,
    ResearchLimits,
)
from src.domain.research.validation import (
    ResearchValidationError,
)
from src.domain.tenant.admission_policy import (
    AdmissionPolicy,
    TenantAdmissionDisabledError,
)


@pytest.fixture
def limits_policy():
    """Создаёт стандартную политику ресурсных ограничений."""
    return LimitsPolicy(
        default_max_cost_usd=Decimal("0.05"),
        hard_max_cost_usd=Decimal("0.10"),
        default_max_tool_calls=20,
        hard_max_tool_calls=50,
        default_deadline_seconds=120,
        hard_max_deadline_seconds=300,
        default_max_total_tokens=50_000,
        hard_max_total_tokens=100_000,
        default_max_llm_calls=10,
        hard_max_llm_calls=20,
        require_explicit_budget=True,
    )


@pytest.fixture
def policy(limits_policy):
    """Создаёт Admission Policy."""
    return AdmissionPolicy(
        limits_policy=limits_policy,
    )


def test_enabled_tenant(policy):
    """Разрешает admission активного tenant."""
    policy.ensure_tenant_eligible(True)


def test_disabled_tenant(policy):
    """Запрещает admission заблокированного tenant."""
    with pytest.raises(
        TenantAdmissionDisabledError,
    ):
        policy.ensure_tenant_eligible(False)


@pytest.mark.parametrize(
    "enabled",
    [None, 0, 1, "true", "false"],
)
def test_invalid_eligibility_state(policy, enabled):
    """Запрещает некорректный тип eligibility."""
    with pytest.raises(ValueError):
        policy.ensure_tenant_eligible(enabled)


@pytest.mark.parametrize(
    "max_length",
    [0, -1, True, 10_001],
)
def test_invalid_query_configuration(
    policy,
    max_length,
):
    """Проверяет допустимый размер query."""
    with pytest.raises(ValueError):
        replace(
            policy,
            max_query_length=max_length,
        )


def test_valid_admission_limits(policy):
    """Вычисляет разрешённые ресурсы исследования."""
    limits = policy.resolve_limits(
        query="Analyze Spotify",
        requested_limits=ResearchLimits(
            max_cost_usd=Decimal("0.05"),
            max_tool_calls=10,
            deadline_seconds=60,
            max_total_tokens=20_000,
        ),
    )

    assert limits.max_cost_usd == Decimal("0.05")
    assert limits.max_tool_calls == 10
    assert limits.deadline_seconds == 60
    assert limits.max_total_tokens == 20_000
    assert limits.max_llm_calls == 10


@pytest.mark.parametrize(
    "query",
    [
        "",
        " ",
        "\x00",
        "x" * 10_001,
        "\ud800",
    ],
)
def test_invalid_query(policy, query):
    """Запрещает некорректный пользовательский запрос."""
    with pytest.raises(ResearchValidationError):
        policy.resolve_limits(
            query=query,
            requested_limits=ResearchLimits(),
        )


def test_configured_query_length(policy):
    """Проверяет дополнительный admission query limit."""
    policy = replace(
        policy,
        max_query_length=100,
    )

    with pytest.raises(ResearchValidationError):
        policy.resolve_limits(
            query="x" * 101,
            requested_limits=ResearchLimits(),
        )


@pytest.mark.parametrize(
    "limits",
    [
        ResearchLimits(
            max_cost_usd=Decimal("0.100000001"),
        ),
        ResearchLimits(
            max_tool_calls=51,
        ),
        ResearchLimits(
            deadline_seconds=301,
        ),
        ResearchLimits(
            max_total_tokens=100_001,
        ),
    ],
)
def test_hard_limits_rejected(policy, limits):
    """Запрещает превышение серверных hard limits."""
    with pytest.raises(ResearchValidationError):
        policy.resolve_limits(
            query="Analyze Spotify",
            requested_limits=limits,
        )


def test_missing_budget_does_not_allow_paid_calls(policy):
    """Отсутствие бюджета не разрешает платные вызовы."""
    limits = policy.resolve_limits(
        query="Analyze Spotify",
        requested_limits=ResearchLimits(),
    )

    assert limits.max_cost_usd == Decimal(0)


def test_explicit_zero_budget(policy):
    """Сохраняет явно переданный нулевой бюджет."""
    limits = policy.resolve_limits(
        query="Analyze Spotify",
        requested_limits=ResearchLimits(
            max_cost_usd=Decimal(0),
        ),
    )

    assert limits.max_cost_usd == Decimal(0)


def test_zero_tokens_disables_llm_calls(policy):
    """Нулевой token budget запрещает LLM-вызовы."""
    limits = policy.resolve_limits(
        query="Analyze Spotify",
        requested_limits=ResearchLimits(
            max_total_tokens=0,
        ),
    )

    assert limits.max_total_tokens == 0
    assert limits.max_llm_calls == 0


def test_hard_limits_boundary(policy):
    """Разрешает значения на границе hard limits."""
    limits = policy.resolve_limits(
        query="Analyze Spotify",
        requested_limits=ResearchLimits(
            max_cost_usd=Decimal("0.10"),
            max_tool_calls=50,
            deadline_seconds=300,
            max_total_tokens=100_000,
        ),
    )

    assert limits.max_cost_usd == Decimal("0.10")
    assert limits.max_tool_calls == 50
    assert limits.deadline_seconds == 300
    assert limits.max_total_tokens == 100_000
