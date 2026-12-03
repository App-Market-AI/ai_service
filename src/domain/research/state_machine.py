from typing import Final

from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
    ResearchTransition,
    ResultKind,
)
from src.domain.research.exceptions import (
    InvalidResearchStateError,
    InvalidResearchTransitionError,
)

ALLOWED_TRANSITIONS: Final = frozenset(
    {
        (
            ResearchStatus.ACCEPTED,
            ResearchStatus.RUNNING,
            ResearchTransition.CLAIM,
        ),
        (
            ResearchStatus.ACCEPTED,
            ResearchStatus.CANCELLED,
            ResearchTransition.CANCEL,
        ),
        (
            ResearchStatus.ACCEPTED,
            ResearchStatus.FAILED,
            ResearchTransition.EXPIRE,
        ),
        (
            ResearchStatus.RUNNING,
            ResearchStatus.SUCCEEDED,
            ResearchTransition.COMPLETE,
        ),
        (
            ResearchStatus.RUNNING,
            ResearchStatus.FAILED,
            ResearchTransition.FAIL,
        ),
        (
            ResearchStatus.RUNNING,
            ResearchStatus.FAILED,
            ResearchTransition.EXPIRE,
        ),
        (
            ResearchStatus.RUNNING,
            ResearchStatus.CANCELLED,
            ResearchTransition.CANCEL,
        ),
        (
            ResearchStatus.RUNNING,
            ResearchStatus.ACCEPTED,
            ResearchTransition.RECOVER,
        ),
    }
)


class ResearchStateMachine:
    """Определяет допустимые переходы и инварианты исследования."""

    @staticmethod
    def can_transition(
        current_status: ResearchStatus,
        target_status: ResearchStatus,
        reason: ResearchTransition,
    ) -> bool:
        """Проверяет допустимость перехода между статусами."""
        return (
            current_status,
            target_status,
            reason,
        ) in ALLOWED_TRANSITIONS

    @classmethod
    def validate_transition(
        cls,
        current_status: ResearchStatus,
        target_status: ResearchStatus,
        reason: ResearchTransition,
    ) -> None:
        """Проверяет переход и выбрасывает исключение при нарушении."""
        if not cls.can_transition(
            current_status=current_status,
            target_status=target_status,
            reason=reason,
        ):
            raise InvalidResearchTransitionError(
                "Invalid research transition: "
                f"{current_status.value} -> {target_status.value}, "
                f"reason={reason.value}"
            )

    @staticmethod
    def validate_result(
        status: ResearchStatus,
        result_kind: ResultKind | None = None,
        error_code: ResearchErrorCode | None = None,
    ) -> None:
        """Проверяет соответствие результата статусу исследования."""

        if result_kind is not None and not isinstance(
            result_kind,
            ResultKind,
        ):
            raise InvalidResearchStateError("Invalid research result kind")

        if error_code is not None and not isinstance(
            error_code,
            ResearchErrorCode,
        ):
            raise InvalidResearchStateError("Invalid research error code")

        match status:
            case ResearchStatus.SUCCEEDED:
                if result_kind is None:
                    raise InvalidResearchStateError(
                        "Succeeded research requires result kind"
                    )

                if error_code is not None:
                    raise InvalidResearchStateError(
                        "Succeeded research cannot contain error code"
                    )

            case ResearchStatus.FAILED:
                if error_code is None:
                    raise InvalidResearchStateError(
                        "Failed research requires error code"
                    )

                if result_kind is not None:
                    raise InvalidResearchStateError(
                        "Failed research cannot contain result kind"
                    )

            case (
                ResearchStatus.ACCEPTED
                | ResearchStatus.RUNNING
                | ResearchStatus.CANCELLED
            ):
                if result_kind is not None:
                    raise InvalidResearchStateError(
                        f"{status.value} research cannot contain result kind"
                    )

                if error_code is not None:
                    raise InvalidResearchStateError(
                        f"{status.value} research cannot contain error code"
                    )

            case _:
                raise InvalidResearchStateError(f"Unknown research status: {status}")

    @classmethod
    def validate_status_change(
        cls,
        current_status: ResearchStatus,
        target_status: ResearchStatus,
        reason: ResearchTransition,
        result_kind: ResultKind | None = None,
        error_code: ResearchErrorCode | None = None,
    ) -> None:
        """Проверяет переход, причину и новое состояние исследования."""
        cls.validate_transition(
            current_status=current_status,
            target_status=target_status,
            reason=reason,
        )

        cls.validate_result(
            status=target_status,
            result_kind=result_kind,
            error_code=error_code,
        )

        if (
            reason == ResearchTransition.EXPIRE
            and error_code != ResearchErrorCode.DEADLINE_EXCEEDED
        ):
            raise InvalidResearchStateError(
                "Expired research requires deadline_exceeded error"
            )

        if (
            reason == ResearchTransition.FAIL
            and error_code == ResearchErrorCode.DEADLINE_EXCEEDED
        ):
            raise InvalidResearchStateError(
                "Deadline failure requires expire transition"
            )
