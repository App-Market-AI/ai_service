from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class LeaseHeartbeatStatus(StrEnum):
    """Определяет возможность продления Worker Lease."""

    EXTENDED = "extended"

    LEASE_LOST = "lease_lost"

    CANCEL_REQUESTED = "cancel_requested"

    DEADLINE_EXCEEDED = "deadline_exceeded"


@dataclass(frozen=True, slots=True)
class HeartbeatDecision:
    """Хранит решение о продлении Lease."""

    status: LeaseHeartbeatStatus

    lease_until: datetime | None = None


@dataclass(frozen=True, slots=True)
class HeartbeatPolicy:
    """Определяет правила продления Worker Lease."""

    lease_seconds: int = 60

    def __post_init__(self) -> None:
        if type(self.lease_seconds) is not int or self.lease_seconds <= 0:
            raise ValueError("Invalid lease duration")

    def evaluate(
        self,
        *,
        now: datetime,
        deadline_at: datetime,
        lease_until: datetime,
        is_running: bool,
        cancel_requested: bool,
        expected_worker_id: str,
        actual_worker_id: str,
        expected_fence: int,
        actual_fence: int,
    ) -> HeartbeatDecision:
        """Проверяет владение и вычисляет новый срок Lease."""

        # Сначала проверяем право владения исследованием.
        if (
            not is_running
            or expected_worker_id != actual_worker_id
            or expected_fence != actual_fence
        ):
            return HeartbeatDecision(
                status=LeaseHeartbeatStatus.LEASE_LOST,
            )

        # Deadline имеет приоритет над отменой.
        if deadline_at <= now:
            return HeartbeatDecision(
                status=LeaseHeartbeatStatus.DEADLINE_EXCEEDED,
            )

        # Истёкшую Lease нельзя восстановить.
        if lease_until <= now:
            return HeartbeatDecision(
                status=LeaseHeartbeatStatus.LEASE_LOST,
            )

        if cancel_requested:
            return HeartbeatDecision(
                status=LeaseHeartbeatStatus.CANCEL_REQUESTED,
            )

        next_lease_until = min(
            deadline_at,
            max(
                lease_until,
                now
                + timedelta(
                    seconds=self.lease_seconds,
                ),
            ),
        )

        return HeartbeatDecision(
            status=LeaseHeartbeatStatus.EXTENDED,
            lease_until=next_lease_until,
        )
