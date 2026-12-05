from dataclasses import FrozenInstanceError, replace
from decimal import Decimal

import pytest

from src.domain.research.limits import (
    EffectiveLimits,
    LimitsPolicy,
    ResearchLimits,
)
from src.domain.research.validation import (
    ResearchValidationError,
    canonical_money,
    parse_money,
)


@pytest.fixture
def policy() -> LimitsPolicy:
    """Создаёт тестовую серверную политику."""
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


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0", Decimal(0)),
        ("0.05", Decimal("0.05")),
        ("0.050000", Decimal("0.05")),
        ("0.000123456", Decimal("0.000123456")),
        ("1", Decimal(1)),
        ("100.00", Decimal(100)),
    ],
)
def test_parse_valid_money(value, expected):
    """Проверяет корректные денежные значения."""
    assert (
        parse_money(
            value,
            field_name="max_cost_usd",
        )
        == expected
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "NaN",
        "sNaN",
        "Infinity",
        "-Infinity",
        "-0.01",
        "-0",
        "+0.05",
        "1e-5",
        "0.0000000001",
        " 0.05",
        "0.05 ",
        "00.05",
        ".05",
        "1.",
        "1_000",
        "0,05",
        "１００",
        "9" * 1000,
        "1000000000000",
    ],
)
def test_parse_invalid_money(value):
    """Проверяет отклонение некорректного Decimal."""
    with pytest.raises(ResearchValidationError):
        parse_money(
            value,
            field_name="max_cost_usd",
        )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal(0), "0"),
        (Decimal("0.000"), "0"),
        (Decimal("0.050000"), "0.05"),
        (Decimal("0.000123456"), "0.000123456"),
        (Decimal("100.00"), "100"),
    ],
)
def test_canonical_money(value, expected):
    """Проверяет нормализацию Decimal."""
    assert canonical_money(value) == expected


def test_empty_limits():
    """Проверяет сохранение отсутствующих ограничений."""
    limits = ResearchLimits()

    assert limits.max_cost_usd is None
    assert limits.max_tool_calls is None
    assert limits.deadline_seconds is None
    assert limits.max_total_tokens is None


def test_resolve_default_limits(policy):
    """Проверяет применение безопасных defaults."""
    limits = policy.resolve(ResearchLimits())

    assert limits.max_cost_usd == Decimal(0)
    assert limits.max_tool_calls == 20
    assert limits.deadline_seconds == 120
    assert limits.max_total_tokens == 50_000
    assert limits.max_llm_calls == 10


def test_configured_default_budget(policy):
    """Проверяет явно разрешённую default budget policy."""
    policy = replace(
        policy,
        require_explicit_budget=False,
    )

    effective = policy.resolve(ResearchLimits())

    assert effective.max_cost_usd == Decimal("0.05")


def test_resolve_explicit_limits(policy):
    """Проверяет применение клиентских ограничений."""
    effective = policy.resolve(
        ResearchLimits(
            max_cost_usd=Decimal("0.03"),
            max_tool_calls=5,
            deadline_seconds=60,
            max_total_tokens=10_000,
        )
    )

    assert effective.max_cost_usd == Decimal("0.03")
    assert effective.max_tool_calls == 5
    assert effective.deadline_seconds == 60
    assert effective.max_total_tokens == 10_000
    assert effective.max_llm_calls == 10


def test_explicit_zero_budget(policy):
    """Проверяет сохранение явно переданного нуля."""
    policy = replace(
        policy,
        require_explicit_budget=False,
    )

    effective = policy.resolve(
        ResearchLimits(
            max_cost_usd=Decimal(0),
        )
    )

    assert effective.max_cost_usd == Decimal(0)


def test_explicit_zero_tool_calls(policy):
    """Проверяет запрет Analytics Tool Calls."""
    effective = policy.resolve(
        ResearchLimits(
            max_tool_calls=0,
        )
    )

    assert effective.max_tool_calls == 0


def test_explicit_zero_tokens(policy):
    """Проверяет запрет расходования LLM-токенов."""
    effective = policy.resolve(
        ResearchLimits(
            max_total_tokens=0,
        )
    )

    assert effective.max_total_tokens == 0
    assert effective.max_llm_calls == 0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_cost_usd": Decimal("-0.01")},
        {"max_cost_usd": Decimal("NaN")},
        {"max_cost_usd": Decimal("Infinity")},
        {"max_cost_usd": Decimal("0.0000000001")},
        {"max_tool_calls": -1},
        {"max_tool_calls": True},
        {"max_tool_calls": 2**32},
        {"deadline_seconds": 0},
        {"deadline_seconds": -1},
        {"deadline_seconds": 2**32},
        {"max_total_tokens": -1},
        {"max_total_tokens": 2**64},
    ],
)
def test_invalid_requested_limits(kwargs):
    """Проверяет инварианты клиентских ограничений."""
    with pytest.raises(ResearchValidationError):
        ResearchLimits(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_cost_usd": Decimal("0.100000001")},
        {"max_tool_calls": 51},
        {"deadline_seconds": 301},
        {"max_total_tokens": 100_001},
    ],
)
def test_limits_above_hard_cap(policy, kwargs):
    """Проверяет отклонение превышения hard cap."""
    limits = ResearchLimits(**kwargs)

    with pytest.raises(
        ResearchValidationError,
        match="hard limit exceeded",
    ):
        policy.resolve(limits)


def test_exact_hard_limits(policy):
    """Проверяет допустимость точного значения hard cap."""
    effective = policy.resolve(
        ResearchLimits(
            max_cost_usd=Decimal("0.10"),
            max_tool_calls=50,
            deadline_seconds=300,
            max_total_tokens=100_000,
        )
    )

    assert effective.max_cost_usd == Decimal("0.10")
    assert effective.max_tool_calls == 50
    assert effective.deadline_seconds == 300
    assert effective.max_total_tokens == 100_000


@pytest.mark.parametrize(
    "kwargs",
    [
        {"default_max_cost_usd": Decimal("0.20")},
        {"default_max_tool_calls": 51},
        {"default_deadline_seconds": 301},
        {"default_max_total_tokens": 100_001},
        {"default_max_llm_calls": 21},
    ],
)
def test_invalid_limits_policy(policy, kwargs):
    """Проверяет согласованность server defaults и caps."""
    with pytest.raises(ResearchValidationError):
        replace(policy, **kwargs)


def test_effective_limits_immutable(policy):
    """Проверяет неизменяемость effective limits."""
    effective = policy.resolve(ResearchLimits())

    with pytest.raises(FrozenInstanceError):
        effective.max_tool_calls = 999


def test_effective_limits_snapshot(policy):
    """Проверяет сериализацию snapshot ограничений."""
    effective = policy.resolve(
        ResearchLimits(
            max_cost_usd=Decimal("0.030000"),
        )
    )

    assert effective.to_dict() == {
        "max_cost_usd": "0.03",
        "max_tool_calls": 20,
        "deadline_seconds": 120,
        "max_total_tokens": 50_000,
        "max_llm_calls": 10,
    }


def test_effective_limits_reject_invalid_deadline():
    """Проверяет невозможность создания Run без deadline."""
    with pytest.raises(ResearchValidationError):
        EffectiveLimits(
            max_cost_usd=Decimal("0.05"),
            max_tool_calls=20,
            deadline_seconds=0,
            max_total_tokens=50_000,
            max_llm_calls=10,
        )
