from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from src.domain.research.metrics import ResearchMetric


@pytest.fixture
def metric():
    """Создаёт корректную аналитическую метрику."""
    return ResearchMetric(
        run_id=uuid4(),
        metric_id="spotify_average_rating",
        name="average_rating",
        value_decimal="2.550000000000",
        unit="stars",
        app_id="com.spotify.music",
        country="us",
        language="en",
        date_from=date(2025, 1, 1),
        date_to=date(2026, 9, 30),
        source_rpc="GetAppReviewSummary",
        data_version="version-1",
        snapshot_id="snapshot-1",
        observed_at=datetime.now(UTC),
    )


def test_valid_metric(metric):
    """Проверяет создание аналитической метрики."""
    assert metric.app_id == "com.spotify.music"
    assert metric.country == "us"

    assert metric.value == Decimal("2.550000000000")


def test_metric_is_immutable(metric):
    """Проверяет неизменяемость аналитического факта."""
    with pytest.raises(FrozenInstanceError):
        metric.value_decimal = "4.95"


@pytest.mark.parametrize(
    "value_decimal",
    [
        "0",
        "1",
        "1000000",
        "0.000000000000001",
        "-12.75",
        "0.230769230769230769",
    ],
)
def test_exact_decimal_values(metric, value_decimal):
    """Проверяет сохранение точного decimal-представления."""
    updated = replace(
        metric,
        value_decimal=value_decimal,
    )

    assert updated.value == Decimal(value_decimal)

    assert str(updated.value_decimal) == value_decimal


@pytest.mark.parametrize(
    "value_decimal",
    [
        "",
        "NaN",
        "Infinity",
        "-Infinity",
        "1e-10",
        "+1",
        "01",
        ".5",
        "1.",
        "1,5",
        " 1 ",
        "9" * 129,
    ],
)
def test_invalid_decimal_values(metric, value_decimal):
    """Проверяет запрет неподдерживаемых числовых форматов."""
    with pytest.raises(ValueError):
        replace(
            metric,
            value_decimal=value_decimal,
        )


@pytest.mark.parametrize(
    "field_name",
    [
        "metric_id",
        "name",
        "unit",
        "app_id",
        "source_rpc",
        "data_version",
    ],
)
@pytest.mark.parametrize(
    "value",
    ["", " ", "\x00"],
)
def test_required_metric_fields(
    metric,
    field_name,
    value,
):
    """Проверяет обязательные поля provenance."""
    with pytest.raises(ValueError):
        replace(
            metric,
            **{field_name: value},
        )


@pytest.mark.parametrize(
    "country",
    ["", "USA", "US", "1a", "u"],
)
def test_invalid_country(metric, country):
    """Проверяет формат country."""
    with pytest.raises(ValueError):
        replace(
            metric,
            country=country,
        )


def test_optional_locale(metric):
    """Проверяет отсутствие необязательных locale filters."""
    updated = replace(
        metric,
        country=None,
        language=None,
    )

    assert updated.country is None
    assert updated.language is None


def test_optional_period(metric):
    """Проверяет метрику без периода."""
    updated = replace(
        metric,
        date_from=None,
        date_to=None,
    )

    assert updated.date_from is None
    assert updated.date_to is None


@pytest.mark.parametrize(
    ("date_from", "date_to"),
    [
        (None, date(2026, 9, 30)),
        (date(2025, 1, 1), None),
        (
            date(2026, 10, 1),
            date(2026, 9, 30),
        ),
    ],
)
def test_invalid_metric_period(
    metric,
    date_from,
    date_to,
):
    """Проверяет согласованность периода метрики."""
    with pytest.raises(ValueError):
        replace(
            metric,
            date_from=date_from,
            date_to=date_to,
        )


def test_naive_observed_at(metric):
    """Проверяет наличие timezone в observed_at."""
    with pytest.raises(ValueError):
        replace(
            metric,
            observed_at=datetime(2026, 12, 5),
        )


def test_optional_snapshot_id(metric):
    """Проверяет отсутствие необязательного snapshot_id."""
    updated = replace(
        metric,
        snapshot_id=None,
    )

    assert updated.snapshot_id is None
