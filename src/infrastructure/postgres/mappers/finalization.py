from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    ResearchFinalizationDTO,
    ResearchFinalizationResultDTO,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.finalization import FinalizationStatus
from src.domain.research.finalization_errors import (
    FinalizationConsistencyError,
)
from src.domain.research.validation import canonical_money

FINALIZATION_RECEIPT_VERSION = 1


class FinalizationMapper:
    """Преобразует данные транзакционной финализации."""

    @staticmethod
    def response_to_dict(
        response: ResearchFinalizationResultDTO,
    ) -> dict[str, Any]:
        """Сериализует результат для durable Command Receipt."""
        return {
            "version": FINALIZATION_RECEIPT_VERSION,
            "run_id": str(response.run_id),
            "tenant_id": response.tenant_id,
            "fence": response.fence,
            "finalization_request_id": str(
                response.finalization_request_id,
            ),
            "status": response.status.value,
            "run_status": (
                response.run_status.value if response.run_status is not None else None
            ),
            "finalized_at": (
                response.finalized_at.isoformat()
                if response.finalized_at is not None
                else None
            ),
            "event_seq": response.event_seq,
        }

    @staticmethod
    def response_from_dict(
        *,
        request: ResearchFinalizationDTO,
        response: Mapping[str, Any],
    ) -> ResearchFinalizationResultDTO:
        """Восстанавливает и проверяет сохранённый результат."""
        try:
            if response["version"] != FINALIZATION_RECEIPT_VERSION:
                raise ValueError(
                    "Unsupported finalization receipt version",
                )

            run_status = response["run_status"]

            finalized_at = response["finalized_at"]

            result = ResearchFinalizationResultDTO(
                run_id=UUID(response["run_id"]),
                tenant_id=response["tenant_id"],
                fence=response["fence"],
                finalization_request_id=UUID(
                    response["finalization_request_id"],
                ),
                status=FinalizationStatus(
                    response["status"],
                ),
                run_status=(
                    ResearchStatus(run_status) if run_status is not None else None
                ),
                finalized_at=(
                    datetime.fromisoformat(finalized_at)
                    if finalized_at is not None
                    else None
                ),
                event_seq=response["event_seq"],
            )

        except (KeyError, TypeError, ValueError) as error:
            raise FinalizationConsistencyError(
                "Invalid finalization command receipt",
            ) from error

        context = request.context

        if (
            result.run_id != context.run_id
            or result.tenant_id != context.tenant_id
            or result.fence != context.fence
            or result.finalization_request_id != context.finalization_request_id
        ):
            raise FinalizationConsistencyError(
                "Finalization receipt identity mismatch",
            )

        if result.status == FinalizationStatus.APPLIED:
            expected_status = (
                ResearchStatus.SUCCEEDED
                if isinstance(request, CompleteResearchDTO)
                else ResearchStatus.FAILED
            )

            if result.run_status != expected_status:
                raise FinalizationConsistencyError(
                    "Finalization receipt operation mismatch",
                )

        return result

    @staticmethod
    def usage_to_dict(
        run: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Создаёт snapshot фактического использования ресурсов."""
        return {
            "tokens_in": run["tokens_in"],
            "tokens_out": run["tokens_out"],
            "cost_usd": canonical_money(
                run["budget_spent_usd"],
            ),
            "llm_calls": run["llm_calls"],
            "tool_calls": run["tool_calls"],
            "unknown_reserved_usd": canonical_money(
                run["budget_unknown_usd"],
            ),
            "unknown_reserved_tokens": run["tokens_unknown"],
            "estimated": run["usage_estimated"],
            "usage_version": run["usage_version"],
        }

    @staticmethod
    def event_to_dict(
        *,
        request: ResearchFinalizationDTO,
        run: Mapping[str, Any],
        target_status: ResearchStatus,
    ) -> dict[str, Any]:
        """Создаёт содержимое терминального события."""
        payload: dict[str, Any] = {
            "status": target_status.value,
            "attempt": run["attempt"],
            "fence": request.context.fence,
        }

        if isinstance(request, CompleteResearchDTO):
            payload["result_kind"] = request.result_kind.value

        else:
            payload["error_code"] = request.error_code.value

        return payload
