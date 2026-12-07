from ai.v1 import ai_execution_pb2

from src.application.schemas.claim_research import (
    ClaimResearchDTO,
)
from src.application.schemas.heartbeat import (
    HeartbeatBatchDTO,
    HeartbeatItemDTO,
)
from src.domain.research.errors import InvalidArgumentError
from src.domain.research.identity import (
    parse_identity_uuid,
)

MAX_BIGINT = 2**63 - 1


class ExecutionRequestMapper:
    """Преобразует внутренние gRPC-запросы в DTO приложения."""

    @staticmethod
    def _parse_tenant_id(value: str) -> int:
        """Проверяет строковое представление tenant ID."""
        if not value or len(value) > 19 or not value.isascii() or not value.isdecimal():
            raise ValueError("Invalid tenant identifier")

        tenant_id = int(value)

        if not 1 <= tenant_id <= MAX_BIGINT:
            raise ValueError("Invalid tenant identifier")

        return tenant_id

    @staticmethod
    def map_claim_research(
        request: ai_execution_pb2.ClaimResearchRequest,
    ) -> ClaimResearchDTO:
        """Формирует команду получения исследований."""
        try:
            return ClaimResearchDTO(
                worker_id=request.worker_id,
                claim_request_id=parse_identity_uuid(
                    request.claim_request_id,
                    "request_id",
                ),
                max_n=request.max_n,
                wait_ms=request.wait_ms,
            )

        except ValueError:
            raise InvalidArgumentError(
                "Invalid claim request",
            ) from None

    @classmethod
    def map_heartbeat_batch(
        cls,
        request: ai_execution_pb2.HeartbeatBatchRequest,
    ) -> HeartbeatBatchDTO:
        """Формирует команду пакетного продления Lease."""
        try:
            if not 1 <= len(request.items) <= 100:
                raise ValueError(
                    "Invalid heartbeat batch size",
                )

            return HeartbeatBatchDTO(
                worker_id=request.worker_id,
                items=tuple(
                    HeartbeatItemDTO(
                        run_id=parse_identity_uuid(
                            item.run_id,
                            "run_id",
                        ),
                        tenant_id=cls._parse_tenant_id(
                            item.tenant_id,
                        ),
                        fence=item.fence,
                    )
                    for item in request.items
                ),
            )

        except ValueError:
            raise InvalidArgumentError(
                "Invalid heartbeat request",
            ) from None
