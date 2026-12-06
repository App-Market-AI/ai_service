from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from src.domain.research.scheduling import (
    MAX_VRUNTIME,
    FairSharePolicy,
    SchedulerPolicy,
    calculate_scheduler_accounting,
)


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        (0, 1),
        (1, 1),
        (9_999, 1),
        (10_000, 1),
        (10_001, 2),
        (20_000, 2),
        (50_000, 5),
        (100_000, 10),
    ],
)
def test_cost_units(tokens, expected):
    """Проверяет округление стоимости исследования."""
    assert FairSharePolicy.cost_units(tokens) == expected


@pytest.mark.parametrize(
    "tokens",
    [-1, True, None, 1.5, 2**63],
)
def test_invalid_token_count(tokens):
    """Отклоняет некорректное количество токенов."""
    with pytest.raises(ValueError):
        FairSharePolicy.cost_units(tokens)


@pytest.mark.parametrize(
    ("weight", "expected"),
    [
        (1, Decimal(5)),
        (2, Decimal("2.5")),
        (5, Decimal(1)),
        (10, Decimal("0.5")),
        (3, Decimal("1.666666666667")),
    ],
)
def test_weighted_charge(weight, expected):
    """Проверяет учёт веса tenant."""
    assert (
        FairSharePolicy.charge(
            max_total_tokens=50_000,
            weight=weight,
        )
        == expected
    )


@pytest.mark.parametrize(
    "weight",
    [0, -1, 11, True, None, 1.5],
)
def test_invalid_weight(weight):
    """Запрещает недопустимый вес tenant."""
    with pytest.raises(ValueError):
        FairSharePolicy.charge(
            max_total_tokens=50_000,
            weight=weight,
        )


@pytest.mark.parametrize(
    ("current", "reference", "expected"),
    [
        ("100", "100", "100"),
        ("0", "100", "95"),
        ("97", "100", "97"),
        ("105", "100", "105"),
        ("0", "3", "0"),
        ("2", "3", "2"),
    ],
)
def test_idle_credit(current, reference, expected):
    """Ограничивает преимущество простаивавшего tenant."""
    policy = FairSharePolicy()

    assert policy.effective_vruntime(
        current=Decimal(current),
        reference=Decimal(reference),
    ) == Decimal(expected)


def test_after_claim():
    """Начисляет стоимость после успешного claim."""
    policy = FairSharePolicy()

    assert policy.after_claim(
        current=Decimal(0),
        reference=Decimal(100),
        max_total_tokens=50_000,
        weight=2,
    ) == Decimal("97.5")


@pytest.mark.parametrize(
    "value",
    [
        Decimal(-1),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        MAX_VRUNTIME + Decimal(1),
    ],
)
def test_invalid_idle_credit(value):
    """Отклоняет некорректную конфигурацию idle credit."""
    with pytest.raises(ValueError):
        FairSharePolicy(
            idle_credit=value,
        )


def test_vruntime_overflow():
    """Запрещает переполнение PostgreSQL NUMERIC."""
    policy = FairSharePolicy()

    with pytest.raises(ValueError):
        policy.after_claim(
            current=MAX_VRUNTIME,
            reference=MAX_VRUNTIME,
            max_total_tokens=10_000,
            weight=1,
        )


@pytest.mark.parametrize(
    ("elapsed_seconds", "expected"),
    [
        (-10, 0),
        (0, 0),
        (29, 0),
        (30, 1),
        (59, 1),
        (60, 2),
        (120, 4),
        (300, 10),
    ],
)
def test_effective_priority(
    elapsed_seconds,
    expected,
):
    """Проверяет увеличение приоритета с учётом ожидания."""
    policy = SchedulerPolicy()

    now = datetime.now(UTC)

    available_at = now - timedelta(
        seconds=elapsed_seconds,
    )

    assert (
        policy.effective_priority(
            available_at=available_at,
            now=now,
        )
        == expected
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_attempts": 0},
        {"max_attempts": -1},
        {"max_attempts": True},
        {"aging_seconds": 0},
        {"aging_seconds": -1},
        {"aging_seconds": True},
        {"idle_credit": Decimal(-1)},
        {"idle_credit": Decimal("NaN")},
    ],
)
def test_invalid_scheduler_policy(overrides):
    """Отклоняет некорректные параметры Scheduler."""
    with pytest.raises(ValueError):
        SchedulerPolicy(**overrides)


def test_scheduler_accounting_without_competitors():
    """Продвигает watermark при отсутствии конкурентов."""
    result = calculate_scheduler_accounting(
        fair_share=FairSharePolicy(),
        tenant_vruntime=Decimal(100),
        shard_vruntime=Decimal(100),
        min_competing_vruntime=None,
        max_total_tokens=50_000,
        weight=1,
    )

    assert result.tenant_vruntime == Decimal(105)

    assert result.shard_vruntime == Decimal(105)


def test_scheduler_accounting_with_competitors():
    """Учитывает виртуальное время конкурирующего tenant."""
    result = calculate_scheduler_accounting(
        fair_share=FairSharePolicy(),
        tenant_vruntime=Decimal(100),
        shard_vruntime=Decimal(100),
        min_competing_vruntime=Decimal(102),
        max_total_tokens=50_000,
        weight=1,
    )

    assert result.tenant_vruntime == Decimal(105)

    assert result.shard_vruntime == Decimal(102)


def test_scheduler_watermark_does_not_decrease():
    """Не уменьшает watermark при возвращении старого tenant."""
    result = calculate_scheduler_accounting(
        fair_share=FairSharePolicy(),
        tenant_vruntime=Decimal(0),
        shard_vruntime=Decimal(100),
        min_competing_vruntime=Decimal(1),
        max_total_tokens=10_000,
        weight=1,
    )

    assert result.tenant_vruntime == Decimal(96)

    assert result.shard_vruntime == Decimal(100)


def test_scheduler_accounting_respects_weight():
    """Учитывает вес tenant при начислении стоимости."""
    result = calculate_scheduler_accounting(
        fair_share=FairSharePolicy(),
        tenant_vruntime=Decimal(100),
        shard_vruntime=Decimal(100),
        min_competing_vruntime=None,
        max_total_tokens=50_000,
        weight=5,
    )

    assert result.tenant_vruntime == Decimal(101)

    assert result.shard_vruntime == Decimal(101)
