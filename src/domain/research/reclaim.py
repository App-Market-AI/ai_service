from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

MAX_RECLAIM_ATTEMPTS = 3


class ReclaimStatus(StrEnum):
    """Результат проверки возможности восстановления исследования."""

    ELIGIBLE = "eligible"
    NOT_RUNNING = "not_running"
    LEASE_ACTIVE = "lease_active"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    ATTEMPTS_EXHAUSTED = "attempts_exhausted"
    CANCEL_REQUESTED = "cancel_requested"
    UNKNOWN_LLM_OPERATIONS = "unknown_llm_operations"
    UNSAFE_CHECKPOINT = "unsafe_checkpoint"


@dataclass(frozen=True, slots=True)
class ReclaimDecision:
    """Хранит решение о возможности восстановления исследования."""

    status: ReclaimStatus

    @property
    def eligible(self) -> bool:
        """Проверяет возможность безопасного восстановления."""
        return self.status == ReclaimStatus.ELIGIBLE


@dataclass(frozen=True, slots=True)
class ReclaimPolicy:
    """Определяет правила восстановления истёкших Worker Lease."""

    max_attempts: int = 3

    lease_seconds: int = 60

    def __post_init__(self) -> None:
        if (
            type(self.max_attempts) is not int
            or not 1 <= self.max_attempts <= MAX_RECLAIM_ATTEMPTS
        ):
            raise ValueError("Invalid maximum attempts")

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
        attempt: int,
        has_unknown_llm_operations: bool,
        checkpoint_is_safe: bool,
    ) -> ReclaimDecision:
        """Проверяет возможность безопасного перехвата исследования."""
        if not is_running:
            return ReclaimDecision(
                ReclaimStatus.NOT_RUNNING,
            )

        if lease_until > now:
            return ReclaimDecision(
                ReclaimStatus.LEASE_ACTIVE,
            )

        if deadline_at <= now:
            return ReclaimDecision(
                ReclaimStatus.DEADLINE_EXCEEDED,
            )

        if cancel_requested:
            return ReclaimDecision(
                ReclaimStatus.CANCEL_REQUESTED,
            )

        if attempt >= self.max_attempts:
            return ReclaimDecision(
                ReclaimStatus.ATTEMPTS_EXHAUSTED,
            )

        if has_unknown_llm_operations:
            return ReclaimDecision(
                ReclaimStatus.UNKNOWN_LLM_OPERATIONS,
            )

        if not checkpoint_is_safe:
            return ReclaimDecision(
                ReclaimStatus.UNSAFE_CHECKPOINT,
            )

        return ReclaimDecision(
            ReclaimStatus.ELIGIBLE,
        )

    def calculate_lease_until(
        self,
        *,
        now: datetime,
        deadline_at: datetime,
    ) -> datetime:
        """Вычисляет срок нового владения исследованием."""
        if deadline_at <= now:
            raise ValueError("Research deadline has expired")

        return min(
            deadline_at,
            now
            + timedelta(
                seconds=self.lease_seconds,
            ),
        )
