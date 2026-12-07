from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
)


class MaintenanceAction(StrEnum):
    """Определяет допустимое действие Sweeper."""

    NONE = "none"

    FINALIZE_CANCELLED = "finalize_cancelled"

    FINALIZE_DEADLINE_EXCEEDED = "finalize_deadline_exceeded"

    FINALIZE_WORKER_LOST = "finalize_worker_lost"

    WAIT_ACCOUNTING = "wait_accounting"


@dataclass(frozen=True, slots=True)
class MaintenanceDecision:
    """Содержит решение о дальнейшей обработке исследования."""

    action: MaintenanceAction

    status: ResearchStatus | None = None

    error_code: ResearchErrorCode | None = None

    @property
    def should_finalize(self) -> bool:
        """Проверяет необходимость терминального перехода."""
        return self.action in {
            MaintenanceAction.FINALIZE_CANCELLED,
            MaintenanceAction.FINALIZE_DEADLINE_EXCEEDED,
            MaintenanceAction.FINALIZE_WORKER_LOST,
        }


class ResearchMaintenancePolicy:
    """Определяет правила терминальной обработки исследований."""

    @classmethod
    def decide(
        cls,
        *,
        status: ResearchStatus,
        now: datetime,
        deadline_at: datetime,
        cancel_requested: bool,
        attempt: int,
        max_attempts: int,
        lease_until: datetime | None,
        accounting_pending: bool,
    ) -> MaintenanceDecision:
        """Определяет допустимое действие на основании состояния Run."""
        if max_attempts <= 0:
            raise ValueError("Invalid max_attempts")

        if attempt < 0:
            raise ValueError("Invalid attempt")

        if status.is_terminal:
            return MaintenanceDecision(
                action=MaintenanceAction.NONE,
            )

        decision = cls._resolve_action(
            status=status,
            now=now,
            deadline_at=deadline_at,
            cancel_requested=cancel_requested,
            attempt=attempt,
            max_attempts=max_attempts,
            lease_until=lease_until,
        )

        if decision.should_finalize and accounting_pending:
            return MaintenanceDecision(
                action=MaintenanceAction.WAIT_ACCOUNTING,
            )

        return decision

    @staticmethod
    def _resolve_action(
        *,
        status: ResearchStatus,
        now: datetime,
        deadline_at: datetime,
        cancel_requested: bool,
        attempt: int,
        max_attempts: int,
        lease_until: datetime | None,
    ) -> MaintenanceDecision:
        """Определяет терминальное действие без учёта бюджета."""
        # Deadline имеет приоритет над остальными причинами.
        if deadline_at <= now:
            return MaintenanceDecision(
                action=(MaintenanceAction.FINALIZE_DEADLINE_EXCEEDED),
                status=ResearchStatus.FAILED,
                error_code=(ResearchErrorCode.DEADLINE_EXCEEDED),
            )

        if status == ResearchStatus.ACCEPTED:
            if cancel_requested:
                return MaintenanceDecision(
                    action=(MaintenanceAction.FINALIZE_CANCELLED),
                    status=ResearchStatus.CANCELLED,
                )

            return MaintenanceDecision(
                action=MaintenanceAction.NONE,
            )

        if status != ResearchStatus.RUNNING:
            return MaintenanceDecision(
                action=MaintenanceAction.NONE,
            )

        if lease_until is None:
            raise ValueError(
                "Running research does not have a lease",
            )

        # Активный Lease не освобождаем до окончания владения.
        if lease_until > now:
            return MaintenanceDecision(
                action=MaintenanceAction.NONE,
            )

        if cancel_requested:
            return MaintenanceDecision(
                action=(MaintenanceAction.FINALIZE_CANCELLED),
                status=ResearchStatus.CANCELLED,
            )

        if attempt >= max_attempts:
            return MaintenanceDecision(
                action=(MaintenanceAction.FINALIZE_WORKER_LOST),
                status=ResearchStatus.FAILED,
                error_code=ResearchErrorCode.WORKER_LOST,
            )

        # Исследование может быть восстановлено обычным Claim.
        return MaintenanceDecision(
            action=MaintenanceAction.NONE,
        )
