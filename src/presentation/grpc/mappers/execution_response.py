from ai.v1 import ai_execution_pb2

from src.application.schemas.claim_research import (
    ClaimResearchResponseDTO,
    ResearchAssignmentDTO,
)
from src.application.schemas.execution_context import (
    ExecutionContextDTO,
)
from src.application.schemas.heartbeat import (
    HeartbeatBatchResponseDTO,
    HeartbeatResultDTO,
)
from src.domain.research.heartbeat import (
    LeaseHeartbeatStatus,
)

HEARTBEAT_STATUS_MAPPING = {
    LeaseHeartbeatStatus.EXTENDED: (ai_execution_pb2.HEARTBEAT_STATUS_EXTENDED),
    LeaseHeartbeatStatus.LEASE_LOST: (ai_execution_pb2.HEARTBEAT_STATUS_LEASE_LOST),
    LeaseHeartbeatStatus.CANCEL_REQUESTED: (
        ai_execution_pb2.HEARTBEAT_STATUS_CANCEL_REQUESTED
    ),
    LeaseHeartbeatStatus.DEADLINE_EXCEEDED: (
        ai_execution_pb2.HEARTBEAT_STATUS_DEADLINE_EXCEEDED
    ),
}


class ExecutionResponseMapper:
    """Преобразует DTO выполнения в protobuf-ответы."""

    @staticmethod
    def map_assignment(
        assignment: ResearchAssignmentDTO,
    ) -> ai_execution_pb2.ResearchAssignment:
        """Формирует подтверждённое назначение исследования."""
        response = ai_execution_pb2.ResearchAssignment(
            run_id=str(assignment.run_id),
            tenant_id=str(assignment.tenant_id),
            worker_id=assignment.worker_id,
            attempt=assignment.attempt,
            fence=assignment.fence,
        )

        response.lease_until.FromDatetime(
            assignment.lease_until,
        )

        response.deadline_at.FromDatetime(
            assignment.deadline_at,
        )

        return response

    @staticmethod
    def map_execution_context(
        context: ExecutionContextDTO,
    ) -> ai_execution_pb2.ResearchExecutionContext:
        """Формирует контекст выполнения исследования."""
        response = ai_execution_pb2.ResearchExecutionContext(
            run_id=str(context.run_id),
            tenant_id=str(context.tenant_id),
            user_id=str(context.user_id),
            worker_id=context.worker_id,
            attempt=context.attempt,
            fence=context.fence,
            query=context.query,
            request_json=context.request_json,
            identity_snapshot_json=(context.identity_snapshot_json),
            effective_limits_json=(context.effective_limits_json),
            payload_schema_version=(context.payload_schema_version),
            state_schema_version=(context.state_schema_version),
            graph_version=context.graph_version,
            model_policy_version=(context.model_policy_version),
        )

        response.lease_until.FromDatetime(
            context.lease_until,
        )

        response.deadline_at.FromDatetime(
            context.deadline_at,
        )

        return response

    @classmethod
    def map_claim_research(
        cls,
        result: ClaimResearchResponseDTO,
    ) -> ai_execution_pb2.ClaimResearchResponse:
        """Формирует результат транзакционного Claim."""
        return ai_execution_pb2.ClaimResearchResponse(
            assignments=[
                cls.map_assignment(assignment) for assignment in result.assignments
            ],
            execution_contexts=[
                cls.map_execution_context(context)
                for context in result.execution_contexts
            ],
            finalized=result.finalized,
        )

    @staticmethod
    def map_heartbeat_result(
        result: HeartbeatResultDTO,
    ) -> ai_execution_pb2.HeartbeatResult:
        """Формирует результат продления одного Lease."""
        response = ai_execution_pb2.HeartbeatResult(
            run_id=str(result.run_id),
            tenant_id=str(result.tenant_id),
            fence=result.fence,
            status=HEARTBEAT_STATUS_MAPPING[result.status],
        )

        if result.lease_until is not None:
            response.lease_until.FromDatetime(
                result.lease_until,
            )

        return response

    @classmethod
    def map_heartbeat_batch(
        cls,
        result: HeartbeatBatchResponseDTO,
    ) -> ai_execution_pb2.HeartbeatBatchResponse:
        """Формирует результат пакетного Heartbeat."""
        return ai_execution_pb2.HeartbeatBatchResponse(
            results=[cls.map_heartbeat_result(item) for item in result.results],
        )
