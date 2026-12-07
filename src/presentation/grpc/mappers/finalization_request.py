from ai.v1 import (
    ai_execution_pb2,
    ai_service_pb2,
)

from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    FailResearchDTO,
    ResearchFinalizationContextDTO,
)
from src.domain.research.enums import (
    ResearchErrorCode,
    ResultKind,
)
from src.domain.research.errors import InvalidArgumentError
from src.domain.research.identity import parse_identity_uuid

MAX_BIGINT = 2**63 - 1


_RESULT_KIND_MAPPING = {
    ai_service_pb2.FULL: ResultKind.FULL,
    ai_service_pb2.PARTIAL: ResultKind.PARTIAL,
    ai_service_pb2.NO_DATA: ResultKind.NO_DATA,
    ai_service_pb2.OUT_OF_SCOPE: ResultKind.OUT_OF_SCOPE,
    ai_service_pb2.CLARIFY: ResultKind.CLARIFY,
}


class FinalizationRequestMapper:
    """Преобразует gRPC-команды финализации в DTO приложения."""

    @staticmethod
    def _parse_tenant_id(
        value: str,
    ) -> int:
        """Проверяет строковое представление tenant ID."""
        if not value or len(value) > 19 or not value.isascii() or not value.isdecimal():
            raise ValueError(
                "Invalid tenant identifier",
            )

        tenant_id = int(value)

        if not 1 <= tenant_id <= MAX_BIGINT:
            raise ValueError(
                "Invalid tenant identifier",
            )

        return tenant_id

    @classmethod
    def _map_context(
        cls,
        context: ai_execution_pb2.ResearchFinalizationContext,
    ) -> ResearchFinalizationContextDTO:
        """Преобразует контекст текущего поколения исследования."""
        return ResearchFinalizationContextDTO(
            worker_id=context.worker_id,
            run_id=parse_identity_uuid(
                context.run_id,
                "run_id",
            ),
            tenant_id=cls._parse_tenant_id(
                context.tenant_id,
            ),
            fence=context.fence,
            finalization_request_id=parse_identity_uuid(
                context.finalization_request_id,
                "request_id",
            ),
        )

    @classmethod
    def map_complete_research(
        cls,
        request: ai_execution_pb2.CompleteResearchRequest,
    ) -> CompleteResearchDTO:
        """Формирует команду успешного завершения исследования."""
        try:
            if not request.HasField("context"):
                raise ValueError(
                    "Finalization context is required",
                )

            result_kind = _RESULT_KIND_MAPPING.get(
                request.result_kind,
            )

            if result_kind is None:
                raise ValueError(
                    "Invalid result kind",
                )

            return CompleteResearchDTO(
                context=cls._map_context(
                    request.context,
                ),
                result_kind=result_kind,
                result_json=request.result_json,
                result_schema_version=(request.result_schema_version),
                warnings=tuple(
                    request.warnings,
                ),
            )

        except ValueError:
            raise InvalidArgumentError(
                "Invalid complete research request",
            ) from None

    @classmethod
    def map_fail_research(
        cls,
        request: ai_execution_pb2.FailResearchRequest,
    ) -> FailResearchDTO:
        """Формирует команду завершения исследования с ошибкой."""
        try:
            if not request.HasField("context"):
                raise ValueError(
                    "Finalization context is required",
                )

            return FailResearchDTO(
                context=cls._map_context(
                    request.context,
                ),
                error_code=ResearchErrorCode(
                    request.error_code,
                ),
            )

        except ValueError:
            raise InvalidArgumentError(
                "Invalid fail research request",
            ) from None
