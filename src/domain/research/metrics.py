import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from src.domain.research.models import validate_aware_datetime
from src.domain.research.validation import validate_uuid

MAX_METRIC_VALUE_LENGTH = 128

DECIMAL_PATTERN = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")

COUNTRY_PATTERN = re.compile(r"[a-z]{2}")


def validate_metric_text(
    value: str,
    *,
    field_name: str,
    max_length: int,
) -> None:
    """Проверяет обязательное текстовое поле метрики."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid metric {field_name}")  # noqa: TRY004

    if not value.strip():
        raise ValueError(f"Invalid metric {field_name}")

    if len(value) > max_length:
        raise ValueError(f"Metric {field_name} exceeds size limit")

    if "\x00" in value:
        raise ValueError(f"Invalid metric {field_name}")

    try:
        value.encode("utf-8")

    except UnicodeError as exc:
        raise ValueError(f"Invalid metric {field_name}") from exc


@dataclass(frozen=True, slots=True)
class ResearchMetric:
    """Неизменяемый аналитический факт с provenance."""

    run_id: UUID

    metric_id: str

    name: str

    value_decimal: str

    unit: str

    app_id: str

    source_rpc: str

    data_version: str

    observed_at: datetime

    country: str | None = None

    language: str | None = None

    date_from: date | None = None

    date_to: date | None = None

    snapshot_id: str | None = None

    def __post_init__(self) -> None:
        """Проверяет значение, scope и provenance метрики."""
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        for field_name, value, max_length in (
            ("metric_id", self.metric_id, 128),
            ("name", self.name, 128),
            ("unit", self.unit, 64),
            ("app_id", self.app_id, 512),
            ("source_rpc", self.source_rpc, 128),
            ("data_version", self.data_version, 256),
        ):
            validate_metric_text(
                value,
                field_name=field_name,
                max_length=max_length,
            )

        if (
            not isinstance(self.value_decimal, str)
            or not 1 <= len(self.value_decimal) <= MAX_METRIC_VALUE_LENGTH
            or DECIMAL_PATTERN.fullmatch(self.value_decimal) is None
        ):
            raise ValueError("Invalid metric decimal value")

        if self.country is not None and (
            not isinstance(self.country, str)
            or COUNTRY_PATTERN.fullmatch(self.country) is None
        ):
            raise ValueError("Invalid metric country")

        if self.language is not None:
            validate_metric_text(
                self.language,
                field_name="language",
                max_length=35,
            )

        if self.snapshot_id is not None:
            validate_metric_text(
                self.snapshot_id,
                field_name="snapshot_id",
                max_length=256,
            )

        self._validate_period()

        validate_aware_datetime(
            self.observed_at,
            "observed_at",
        )

    def _validate_period(self) -> None:
        """Проверяет согласованность периода метрики."""
        if self.date_from is None and self.date_to is None:
            return

        if self.date_from is None or self.date_to is None:
            raise ValueError("Metric period must contain both dates")

        if type(self.date_from) is not date or type(self.date_to) is not date:
            raise ValueError("Invalid metric period dates")

        if self.date_from > self.date_to:
            raise ValueError("Invalid metric period")

    @property
    def value(self) -> Decimal:
        """Возвращает точное числовое значение метрики."""
        return Decimal(self.value_decimal)
