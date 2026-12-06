import hashlib
import json

from src.application.schemas.claim_research import (
    ClaimResearchDTO,
)


def calculate_claim_request_hash(
    request: ClaimResearchDTO,
) -> bytes:
    """Вычисляет стабильный hash параметров ClaimResearch."""
    payload = {
        "version": 1,
        "command_type": "claim_research",
        "worker_id": request.worker_id,
        "max_n": request.max_n,
        "wait_ms": request.wait_ms,
    }

    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")

    return hashlib.sha256(serialized).digest()
