import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Final
from uuid import UUID

MAX_INT64: Final[int] = 2**63 - 1

MAX_UINT32: Final[int] = 2**32 - 1

MAX_UINT64: Final[int] = 2**64 - 1


DECIMAL_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,9})?"
)


class ResearchValidationError(ValueError):
    """Ошибка валидации входящих данных исследования."""

    def __init__(
        self,
        field_name: str,
        reason: str,
    ) -> None:
        self.field_name = field_name
        self.reason = reason

        super().__init__(f"Invalid {field_name}: {reason}")


def validate_aware_datetime(
    value: datetime,
    field_name: str,
) -> None:
    """Проверяет наличие timezone у даты и времени."""
    if not isinstance(value, datetime):
        raise ValueError(f"Invalid {field_name}")  # noqa: TRY004

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


def validate_integer(
    value: int,
    *,
    field_name: str,
    minimum: int,
    maximum: int,
) -> int:
    """Проверяет тип и допустимый диапазон целого числа."""
    if type(value) is not int:
        raise ResearchValidationError(
            field_name,
            "must be an integer",
        )

    if not minimum <= value <= maximum:
        raise ResearchValidationError(
            field_name,
            "value is out of range",
        )

    return value


def validate_uuid(
    value: UUID,
    *,
    field_name: str,
) -> UUID:
    """Проверяет доменное представление UUID."""
    if not isinstance(value, UUID):
        raise ResearchValidationError(
            field_name,
            "must be a UUID",
        )

    if value.int == 0:
        raise ResearchValidationError(
            field_name,
            "nil UUID is not allowed",
        )

    return value


def parse_money(
    value: str,
    *,
    field_name: str,
) -> Decimal:
    """Преобразует canonical decimal string в Decimal."""
    if not isinstance(value, str):
        raise ResearchValidationError(
            field_name,
            "must be a decimal string",
        )

    if DECIMAL_PATTERN.fullmatch(value) is None:
        raise ResearchValidationError(
            field_name,
            "invalid decimal format",
        )

    try:
        amount = Decimal(value)

    except InvalidOperation:
        raise ResearchValidationError(
            field_name,
            "invalid decimal value",
        ) from None

    return validate_money(
        amount,
        field_name=field_name,
    )


def validate_money(
    value: Decimal,
    *,
    field_name: str,
) -> Decimal:
    """Проверяет точность и допустимость денежного значения."""
    if not isinstance(value, Decimal):
        raise ResearchValidationError(
            field_name,
            "must be Decimal",
        )

    if not value.is_finite():
        raise ResearchValidationError(
            field_name,
            "must be finite",
        )

    if value < 0:
        raise ResearchValidationError(
            field_name,
            "must not be negative",
        )

    if value >= Decimal(1000000000000):
        raise ResearchValidationError(
            field_name,
            "value is out of range",
        )

    exponent = value.as_tuple().exponent

    if not isinstance(exponent, int) or exponent < -9:
        raise ResearchValidationError(
            field_name,
            "maximum decimal precision is 9",
        )

    return value


def canonical_money(value: Decimal) -> str:
    """Возвращает детерминированное представление Decimal."""
    validate_money(
        value,
        field_name="money",
    )

    if value == 0:
        return "0"

    result = format(value, "f")

    if "." in result:
        result = result.rstrip("0").rstrip(".")

    return result


def normalize_query(
    value: str,
    *,
    max_length: int,
) -> str:
    """Проверяет и нормализует пользовательский запрос."""
    if not isinstance(value, str):
        raise ResearchValidationError(
            "query",
            "must be a string",
        )

    # Проверяем исходную длину до нормализации.
    if len(value) > max_length:
        raise ResearchValidationError(
            "query",
            "maximum length exceeded",
        )

    if "\x00" in value:
        raise ResearchValidationError(
            "query",
            "null character is not allowed",
        )

    try:
        value.encode("utf-8")

    except UnicodeEncodeError:
        raise ResearchValidationError(
            "query",
            "invalid Unicode content",
        ) from None

    normalized = value.strip()

    if not normalized:
        raise ResearchValidationError(
            "query",
            "must not be empty",
        )

    return normalized
