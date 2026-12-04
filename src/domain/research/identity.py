import re
from dataclasses import dataclass
from typing import Final
from uuid import UUID

MAX_BIGINT: Final[int] = 2**63 - 1

BIGINT_PATTERN: Final[re.Pattern[str]] = re.compile(r"[1-9][0-9]{0,18}")


class InvalidIdentityError(ValueError):
    """Ошибка формата идентификатора пользователя или исследования."""

    def __init__(self, field_name: str) -> None:
        self.field_name = field_name

        super().__init__(f"Invalid {field_name}")


def parse_identity_id(
    value: str,
    field_name: str,
) -> int:
    """Преобразует canonical BIGINT string в целое число."""
    if not isinstance(value, str):
        raise InvalidIdentityError(field_name)

    if BIGINT_PATTERN.fullmatch(value) is None:
        raise InvalidIdentityError(field_name)

    identifier = int(value)

    if identifier > MAX_BIGINT:
        raise InvalidIdentityError(field_name)

    return identifier


def parse_identity_uuid(
    value: str,
    field_name: str,
) -> UUID:
    """Проверяет UUID в каноническом строковом представлении."""
    if not isinstance(value, str):
        raise InvalidIdentityError(field_name)

    if len(value) != 36:
        raise InvalidIdentityError(field_name)

    try:
        identifier = UUID(value)

    except ValueError:
        raise InvalidIdentityError(field_name) from None

    if str(identifier) != value:
        raise InvalidIdentityError(field_name)

    if identifier.int == 0:
        raise InvalidIdentityError(field_name)

    return identifier


@dataclass(frozen=True, slots=True)
class ResearchIdentity:
    """Проверенная по формату identity внутреннего запроса."""

    tenant_id: int

    user_id: int

    def __post_init__(self) -> None:
        """Проверяет инварианты доменной модели."""
        for field_name, value in (
            ("tenant_id", self.tenant_id),
            ("user_id", self.user_id),
        ):
            if type(value) is not int:
                raise InvalidIdentityError(field_name)

            if not 1 <= value <= MAX_BIGINT:
                raise InvalidIdentityError(field_name)

    @classmethod
    def from_wire(
        cls,
        *,
        tenant_id: str,
        user_id: str,
    ) -> ResearchIdentity:
        """Создаёт identity из полей protobuf-запроса."""
        return cls(
            tenant_id=parse_identity_id(
                tenant_id,
                "tenant_id",
            ),
            user_id=parse_identity_id(
                user_id,
                "user_id",
            ),
        )
