from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.domain.research.heartbeat import LeaseHeartbeatStatus

MAX_BIGINT = 2**63 - 1

MAX_HEARTBEAT_BATCH_SIZE = 100


@dataclass(frozen=True, slots=True)
class HeartbeatItemDTO:
    """Идентифицирует поколение владения исследованием."""

    run_id: UUID

    tenant_id: int

    fence: int

    def __post_init__(self) -> None:
        if not isinstance(self.run_id, UUID) or self.run_id.int == 0:
            raise ValueError("Invalid run identifier")

        if type(self.tenant_id) is not int or not 1 <= self.tenant_id <= MAX_BIGINT:
            raise ValueError("Invalid tenant identifier")

        if type(self.fence) is not int or not 1 <= self.fence <= MAX_BIGINT:
            raise ValueError("Invalid fencing token")


@dataclass(frozen=True, slots=True)
class HeartbeatBatchDTO:
    """Команда пакетного продления Worker Lease."""

    worker_id: str

    items: tuple[HeartbeatItemDTO, ...]

    def __post_init__(self) -> None:
        if (
            not isinstance(self.worker_id, str)
            or not 1 <= len(self.worker_id) <= 128
            or not all(33 <= ord(character) <= 126 for character in self.worker_id)
        ):
            raise ValueError("Invalid worker identifier")

        if not isinstance(self.items, tuple):
            raise ValueError("Heartbeat items must be immutable")  # noqa: TRY004

        if not 1 <= len(self.items) <= MAX_HEARTBEAT_BATCH_SIZE:
            raise ValueError("Invalid heartbeat batch size")

        if not all(isinstance(item, HeartbeatItemDTO) for item in self.items):
            raise ValueError("Invalid heartbeat item")

        run_ids = {item.run_id for item in self.items}

        if len(run_ids) != len(self.items):
            raise ValueError("Duplicate heartbeat run identifier")


@dataclass(frozen=True, slots=True)
class HeartbeatResultDTO:
    """Результат обработки одного исследования."""

    run_id: UUID

    tenant_id: int

    fence: int

    status: LeaseHeartbeatStatus

    lease_until: datetime | None = None


@dataclass(frozen=True, slots=True)
class HeartbeatBatchResponseDTO:
    """Результат пакетного продления Worker Lease."""

    results: tuple[HeartbeatResultDTO, ...]

    @property
    def extended_count(self) -> int:
        """Возвращает количество продлённых Lease."""
        return sum(
            result.status == LeaseHeartbeatStatus.EXTENDED for result in self.results
        )

    @property
    def rejected_count(self) -> int:
        """Возвращает количество непродлённых Lease."""
        return len(self.results) - self.extended_count
