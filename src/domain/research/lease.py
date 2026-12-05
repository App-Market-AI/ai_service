from dataclasses import dataclass
from datetime import UTC, datetime

from src.domain.research.validation import (
    MAX_INT64,
    validate_aware_datetime,
    validate_integer,
)


@dataclass(frozen=True, slots=True)
class FencingToken:
    """Монотонный токен владения исследованием."""

    value: int = 0

    def __post_init__(self) -> None:
        """Проверяет допустимый диапазон токена."""
        validate_integer(
            self.value,
            field_name="fence",
            minimum=0,
            maximum=MAX_INT64,
        )

    @property
    def is_assigned(self) -> bool:
        """Определяет, был ли назначен токен."""
        return self.value > 0

    def next(self) -> FencingToken:
        """Возвращает токен следующей попытки выполнения."""
        if self.value == MAX_INT64:
            raise OverflowError("Fencing token exhausted")

        return FencingToken(
            value=self.value + 1,
        )


@dataclass(frozen=True, slots=True)
class ResearchLease:
    """Временное право Worker на выполнение исследования."""

    worker_id: str

    fence: int

    expires_at: datetime

    def __post_init__(self) -> None:
        """Проверяет инварианты Worker Lease."""
        if (
            not isinstance(self.worker_id, str)
            or not self.worker_id.strip()
            or len(self.worker_id) > 128
            or "\x00" in self.worker_id
        ):
            raise ValueError("Invalid worker_id")

        token = FencingToken(
            self.fence,
        )

        if not token.is_assigned:
            raise ValueError("Lease requires assigned fencing token")

        validate_aware_datetime(
            self.expires_at,
            "lease.expires_at",
        )

    @property
    def fencing_token(self) -> FencingToken:
        """Возвращает типизированный fencing token."""
        return FencingToken(
            self.fence,
        )

    def is_active(
        self,
        now: datetime,
    ) -> bool:
        """Проверяет, что Lease ещё не истёк."""
        validate_aware_datetime(
            now,
            "now",
        )

        return now.astimezone(UTC) < self.expires_at.astimezone(UTC)

    def belongs_to(
        self,
        *,
        worker_id: str,
        fence: int,
    ) -> bool:
        """Проверяет принадлежность Lease конкретному Worker."""
        token = FencingToken(fence)

        return (
            token.is_assigned
            and self.worker_id == worker_id
            and self.fence == token.value
        )


WorkerLease = ResearchLease
