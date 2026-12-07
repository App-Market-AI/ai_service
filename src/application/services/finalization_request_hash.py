import hashlib
import json

from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    FailResearchDTO,
    ResearchFinalizationDTO,
)
from src.domain.research.finalization import (
    FinalizationOperation,
)

FINALIZATION_COMMAND_TYPE = "research_finalization"

FINALIZATION_HASH_VERSION = 1


def calculate_finalization_request_hash(
    request: ResearchFinalizationDTO,
) -> bytes:
    """Вычисляет стабильный hash команды финализации."""
    context = request.context

    payload: dict[str, object] = {
        "version": FINALIZATION_HASH_VERSION,
        "command_type": FINALIZATION_COMMAND_TYPE,
        "worker_id": context.worker_id,
        "run_id": str(context.run_id),
        "tenant_id": context.tenant_id,
        "fence": context.fence,
    }

    match request:
        case CompleteResearchDTO():
            payload.update(
                {
                    "operation": FinalizationOperation.COMPLETE.value,
                    "result_kind": request.result_kind.value,
                    "result_json": request.result_json,
                    "result_schema_version": (request.result_schema_version),
                    "warnings": list(request.warnings),
                }
            )

        case FailResearchDTO():
            payload.update(
                {
                    "operation": FinalizationOperation.FAIL.value,
                    "error_code": request.error_code.value,
                }
            )

        case _:
            raise ValueError(
                "Unsupported finalization command",
            )

    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")

    return hashlib.sha256(
        serialized,
    ).digest()
