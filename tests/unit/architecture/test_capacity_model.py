from decimal import Decimal

import pytest

from scripts.capacity_model import (
    CapacityInput,
    calculate_capacity,
)


def test_default_capacity():
    """Проверяет расчёт стандартного профиля нагрузки."""

    result = calculate_capacity(
        CapacityInput(),
    )

    assert result.research_rps == Decimal(1)

    assert result.average_active_runs == Decimal(19)

    assert result.effective_worker_capacity == Decimal(35)

    assert result.required_worker_replicas == 1

    assert result.analytics_rps == Decimal("4.15")

    assert result.planned_analytics_rps == Decimal("5.1875")

    assert result.llm_rpm == Decimal(177)

    assert result.llm_tpm == Decimal(885000)

    assert result.postgres_execution_tps == Decimal(26)


def test_peak_capacity():
    """Проверяет профиль пиковой нагрузки."""

    result = calculate_capacity(
        CapacityInput(
            research_rps=Decimal(5),
        ),
    )

    assert result.average_active_runs == Decimal(95)

    assert result.required_worker_replicas == 3

    assert result.analytics_rps == Decimal("20.75")

    assert result.planned_analytics_rps == Decimal("25.9375")

    assert result.llm_rpm == Decimal(885)

    assert result.llm_tpm == Decimal(4425000)

    assert result.postgres_execution_tps == Decimal(130)


@pytest.mark.parametrize(
    ("research_rps", "expected_workers"),
    [
        ("0", 0),
        ("0.1", 1),
        ("0.2", 1),
        ("1", 1),
        ("2", 2),
        ("5", 3),
        ("10", 6),
        ("20", 11),
        ("50", 28),
    ],
)
def test_required_worker_replicas(
    research_rps: str,
    expected_workers: int,
):
    """Проверяет количество необходимых Worker."""

    result = calculate_capacity(
        CapacityInput(
            research_rps=Decimal(research_rps),
        ),
    )

    assert result.required_worker_replicas == expected_workers


def test_llm_cost():
    """Проверяет расчёт стоимости LLM."""

    result = calculate_capacity(
        CapacityInput(),
    )

    assert result.llm_cost_per_call == Decimal("0.0022")

    assert result.llm_cost_per_research == Decimal("0.00649")

    assert result.llm_cost_per_hour == Decimal("23.364")


def test_peak_llm_cost():
    """Проверяет стоимость при пиковой нагрузке."""

    result = calculate_capacity(
        CapacityInput(
            research_rps=Decimal(5),
        ),
    )

    assert result.llm_cost_per_hour == Decimal("116.82")


def test_heartbeat_capacity():
    """Проверяет расчёт нагрузки Heartbeat."""

    result = calculate_capacity(
        CapacityInput(
            research_rps=Decimal(5),
            heartbeat_seconds=15,
        ),
    )

    assert result.heartbeat_rps == (Decimal(95) / Decimal(15))


def test_zero_traffic():
    """Проверяет модель при отсутствии исследований."""

    result = calculate_capacity(
        CapacityInput(
            research_rps=Decimal(0),
        ),
    )

    assert result.average_active_runs == 0

    assert result.required_worker_replicas == 0

    assert result.analytics_rps == 0

    assert result.llm_rpm == 0

    assert result.llm_tpm == 0

    assert result.llm_cost_per_hour == 0

    assert result.postgres_execution_tps == 0

    assert result.heartbeat_rps == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"research_rps": Decimal(-1)},
        {"research_rps": Decimal("NaN")},
        {"research_rps": Decimal("Infinity")},
        {"average_execution_seconds": Decimal(0)},
        {"average_execution_seconds": Decimal(-1)},
        {"average_execution_seconds": Decimal("NaN")},
        {"worker_max_active_runs": 0},
        {"worker_max_active_runs": -1},
        {"worker_target_utilization": Decimal(0)},
        {"worker_target_utilization": Decimal("-0.1")},
        {"worker_target_utilization": Decimal("1.1")},
        {"worker_target_utilization": Decimal("NaN")},
        {"average_analytics_calls": Decimal(-1)},
        {"analytics_capacity_factor": Decimal("0.5")},
        {"analytics_capacity_factor": Decimal("NaN")},
        {"average_llm_calls": Decimal(-1)},
        {"average_input_tokens": -1},
        {"average_output_tokens": -1},
        {"input_price_per_million": Decimal("-0.1")},
        {"output_price_per_million": Decimal("-0.1")},
        {"average_postgres_transactions": Decimal(-1)},
        {"heartbeat_seconds": 0},
    ],
)
def test_invalid_capacity_input(
    overrides: dict,
):
    """Проверяет отклонение некорректных параметров."""

    with pytest.raises(ValueError):
        CapacityInput(**overrides)
