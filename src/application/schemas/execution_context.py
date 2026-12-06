from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class ExecutionContextDTO:
    """Неизменяемый контекст выполнения исследования."""

    run_id: UUID

    tenant_id: int

    user_id: int

    worker_id: str

    attempt: int

    fence: int

    query: str

    request_json: str

    identity_snapshot_json: str

    effective_limits_json: str

    payload_schema_version: int

    state_schema_version: int

    graph_version: str

    model_policy_version: str

    lease_until: datetime

    deadline_at: datetime
