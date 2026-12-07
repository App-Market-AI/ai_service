from src.domain.research.errors import (
    AlreadyExistsError,
    ApplicationError,
    FailedPreconditionError,
    InternalError,
    ServiceUnavailableError,
)
from src.domain.research.finalization_errors import (
    FinalizationConsistencyError,
    FinalizationError,
    FinalizationIdempotencyConflictError,
    FinalizationOwnershipChangedError,
    FinalizationReceiptExpiredError,
    FinalizationReservationsPendingError,
    FinalizationShardChangedError,
)


class FinalizationErrorMapper:
    """Преобразует ошибки финализации в прикладные исключения."""

    @staticmethod
    def map_error(
        error: FinalizationError,
    ) -> ApplicationError:
        """Формирует безопасную прикладную ошибку финализации."""
        if isinstance(
            error,
            FinalizationIdempotencyConflictError,
        ):
            return AlreadyExistsError(
                "Finalization command already exists",
            )

        if isinstance(
            error,
            FinalizationReceiptExpiredError,
        ):
            return FailedPreconditionError(
                "Finalization receipt expired",
            )

        if isinstance(
            error,
            FinalizationReservationsPendingError,
        ):
            return FailedPreconditionError(
                "Research resource accounting is incomplete",
            )

        if isinstance(
            error,
            (
                FinalizationShardChangedError,
                FinalizationOwnershipChangedError,
            ),
        ):
            return ServiceUnavailableError(
                "Finalization state changed",
            )

        if isinstance(
            error,
            FinalizationConsistencyError,
        ):
            return InternalError(
                "Finalization consistency error",
            )

        return InternalError(
            "Internal finalization error",
        )
