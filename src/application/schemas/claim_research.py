from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.application.schemas.execution_context import (
    ExecutionContextDTO,
)


@dataclass(frozen=True, slots=True)
class ClaimResearchDTO:
    """Запрос Worker на получение исследований."""

    worker_id: str

    claim_request_id: UUID

    max_n: int = 10

    wait_ms: int = 0

    def __post_init__(self) -> None:
        """Проверяет параметры запроса назначения."""
        if (
            not isinstance(self.worker_id, str)
            or not 1 <= len(self.worker_id) <= 128
            or self.worker_id != self.worker_id.strip()
            or not all(33 <= ord(char) <= 126 for char in self.worker_id)
        ):
            raise ValueError("Invalid worker identity")

        if (
            not isinstance(self.claim_request_id, UUID)
            or self.claim_request_id.int == 0
        ):
            raise ValueError("Invalid claim request ID")

        if type(self.max_n) is not int or not 1 <= self.max_n <= 10:
            raise ValueError("Invalid claim batch size")

        if type(self.wait_ms) is not int or not 0 <= self.wait_ms <= 10_000:
            raise ValueError("Invalid claim wait interval")


@dataclass(frozen=True, slots=True)
class ResearchAssignmentDTO:
    """Назначение исследования конкретному Worker."""

    run_id: UUID

    tenant_id: int

    worker_id: str

    attempt: int

    fence: int

    lease_until: datetime

    deadline_at: datetime


@dataclass(frozen=True, slots=True)
class ClaimResearchResponseDTO:
    """Результат получения доступных исследований."""

    assignments: tuple[ResearchAssignmentDTO, ...]

    execution_contexts: tuple[ExecutionContextDTO, ...] = ()

    finalized: bool = True

    @property
    def no_work(self) -> bool:
        """Проверяет отсутствие назначений."""
        return not self.assignments
