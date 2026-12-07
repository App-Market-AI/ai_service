from ai.v1 import (
    ai_execution_pb2,
    ai_service_pb2,
)

from src.application.schemas.research_finalization import (
    ResearchFinalizationResultDTO,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.finalization import FinalizationStatus
from src.presentation.grpc.mappers.research_response import (
    format_datetime,
)

_FINALIZATION_STATUS_MAPPING = {
    FinalizationStatus.APPLIED: (ai_execution_pb2.FINALIZATION_STATUS_APPLIED),
    FinalizationStatus.LEASE_LOST: (ai_execution_pb2.FINALIZATION_STATUS_LEASE_LOST),
    FinalizationStatus.CANCEL_REQUESTED: (
        ai_execution_pb2.FINALIZATION_STATUS_CANCEL_REQUESTED
    ),
    FinalizationStatus.DEADLINE_EXCEEDED: (
        ai_execution_pb2.FINALIZATION_STATUS_DEADLINE_EXCEEDED
    ),
    FinalizationStatus.ALREADY_TERMINAL: (
        ai_execution_pb2.FINALIZATION_STATUS_ALREADY_TERMINAL
    ),
}


_TERMINAL_RUN_STATUS_MAPPING = {
    ResearchStatus.SUCCEEDED: ai_service_pb2.SUCCEEDED,
    ResearchStatus.FAILED: ai_service_pb2.FAILED,
}


class FinalizationResponseMapper:
    """Преобразует результаты финализации в protobuf-ответы."""

    @staticmethod
    def map_result(
        result: ResearchFinalizationResultDTO,
    ) -> ai_execution_pb2.ResearchFinalizationResult:
        """Формирует подтверждённый результат команды финализации."""
        response = ai_execution_pb2.ResearchFinalizationResult(
            run_id=str(
                result.run_id,
            ),
            tenant_id=str(
                result.tenant_id,
            ),
            fence=result.fence,
            finalization_request_id=str(
                result.finalization_request_id,
            ),
            status=_FINALIZATION_STATUS_MAPPING[result.status],
        )

        if result.run_status is not None:
            response.run_status = _TERMINAL_RUN_STATUS_MAPPING[result.run_status]

        if result.finalized_at is not None:
            response.finalized_at.CopyFrom(
                format_datetime(
                    result.finalized_at,
                ),
            )

        if result.event_seq is not None:
            response.event_seq = result.event_seq

        return response

    @classmethod
    def map_complete_research(
        cls,
        result: ResearchFinalizationResultDTO,
    ) -> ai_execution_pb2.CompleteResearchResponse:
        """Формирует результат команды CompleteResearch."""
        if (
            result.status == FinalizationStatus.APPLIED
            and result.run_status != ResearchStatus.SUCCEEDED
        ):
            raise ValueError(
                "Invalid complete research result status",
            )

        return ai_execution_pb2.CompleteResearchResponse(
            result=cls.map_result(
                result,
            ),
        )

    @classmethod
    def map_fail_research(
        cls,
        result: ResearchFinalizationResultDTO,
    ) -> ai_execution_pb2.FailResearchResponse:
        """Формирует результат команды FailResearch."""
        if (
            result.status == FinalizationStatus.APPLIED
            and result.run_status != ResearchStatus.FAILED
        ):
            raise ValueError(
                "Invalid fail research result status",
            )

        return ai_execution_pb2.FailResearchResponse(
            result=cls.map_result(
                result,
            ),
        )
