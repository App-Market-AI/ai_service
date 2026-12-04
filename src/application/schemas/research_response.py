from dataclasses import dataclass
from uuid import UUID

from src.domain.research.enums import ResearchStatus
from src.domain.research.validation import (
    ResearchValidationError,
    validate_uuid,
)


@dataclass(frozen=True, slots=True)
class StartResearchResponseDTO:
    """Результат принятия аналитического исследования."""

    run_id: UUID

    status: ResearchStatus

    def __post_init__(self) -> None:
        """Проверяет корректность результата принятия."""
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        if not isinstance(
            self.status,
            ResearchStatus,
        ):
            raise ResearchValidationError(
                "status",
                "invalid research status",
            )


@dataclass(frozen=True, slots=True)
class CancelRunResponseDTO:
    """Результат запроса отмены исследования."""

    status: ResearchStatus

    cancel_requested: bool

    def __post_init__(self) -> None:
        """Проверяет корректность результата отмены."""
        if not isinstance(
            self.status,
            ResearchStatus,
        ):
            raise ResearchValidationError(
                "status",
                "invalid research status",
            )

        if type(self.cancel_requested) is not bool:
            raise ResearchValidationError(
                "cancel_requested",
                "must be boolean",
            )
