from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from src.domain.research.enums import (
    ResearchStatus,
    ResearchTransition,
)
from src.domain.research.state_machine import ResearchStateMachine


class FinalizationOperation(StrEnum):
    """Определяет тип команды финализации."""

    COMPLETE = "complete"

    FAIL = "fail"


class FinalizationStatus(StrEnum):
    """Определяет результат обработки команды финализации."""

    APPLIED = "applied"

    LEASE_LOST = "lease_lost"

    CANCEL_REQUESTED = "cancel_requested"

    DEADLINE_EXCEEDED = "deadline_exceeded"

    ALREADY_TERMINAL = "already_terminal"


@dataclass(frozen=True, slots=True)
class FinalizationDecision:
    """Хранит решение о возможности завершения исследования."""

    status: FinalizationStatus

    target_status: ResearchStatus | None = None


class FinalizationPolicy:
    """Определяет правила завершения исследования Worker."""

    @staticmethod
    def evaluate(
        *,
        operation: FinalizationOperation,
        now: datetime,
        current_status: ResearchStatus,
        deadline_at: datetime,
        cancel_requested: bool,
        expected_worker_id: str,
        expected_fence: int,
        run_fence: int,
        actual_worker_id: str | None,
        lease_fence: int | None,
        lease_until: datetime | None,
    ) -> FinalizationDecision:
        """Проверяет текущее поколение и возможность финализации."""
        if (
            current_status != ResearchStatus.RUNNING
            or expected_fence != run_fence
            or expected_worker_id != actual_worker_id
            or expected_fence != lease_fence
            or lease_until is None
        ):
            return FinalizationDecision(
                status=FinalizationStatus.LEASE_LOST,
            )

        if deadline_at <= now:
            return FinalizationDecision(
                status=FinalizationStatus.DEADLINE_EXCEEDED,
            )

        if lease_until <= now:
            return FinalizationDecision(
                status=FinalizationStatus.LEASE_LOST,
            )

        if cancel_requested:
            return FinalizationDecision(
                status=FinalizationStatus.CANCEL_REQUESTED,
            )

        match operation:
            case FinalizationOperation.COMPLETE:
                target_status = ResearchStatus.SUCCEEDED

                transition = ResearchTransition.COMPLETE

            case FinalizationOperation.FAIL:
                target_status = ResearchStatus.FAILED

                transition = ResearchTransition.FAIL

            case _:
                raise ValueError(
                    "Invalid finalization operation",
                )

        ResearchStateMachine.validate_transition(
            current_status=current_status,
            target_status=target_status,
            reason=transition,
        )

        return FinalizationDecision(
            status=FinalizationStatus.APPLIED,
            target_status=target_status,
        )
