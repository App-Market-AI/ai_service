import json
from collections.abc import Mapping
from typing import Any

from src.application.schemas.execution_context import (
    ExecutionContextDTO,
)
from src.domain.research.claim_errors import (
    ClaimConsistencyError,
)


class ExecutionContextMapper:
    """Преобразует PostgreSQL snapshot в контекст выполнения."""

    @staticmethod
    def _serialize(
        value: dict[str, Any],
    ) -> str:
        """Сериализует JSON-объект в неизменяемую строку."""
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

    @classmethod
    def to_dto(
        cls,
        row: Mapping[str, Any],
    ) -> ExecutionContextDTO:
        """Создаёт контекст исследования для Worker."""
        request = row["request"]

        identity = row["identity_snapshot"]

        limits = row["effective_limits"]

        if not isinstance(request, dict):
            raise ClaimConsistencyError("Invalid execution request")

        if not isinstance(identity, dict):
            raise ClaimConsistencyError("Invalid execution identity")

        if not isinstance(limits, dict):
            raise ClaimConsistencyError("Invalid execution limits")

        query = request.get("query")

        if not isinstance(query, str) or not query.strip():
            raise ClaimConsistencyError("Invalid execution query")

        return ExecutionContextDTO(
            run_id=row["run_id"],
            tenant_id=row["tenant_id"],
            user_id=row["user_id"],
            worker_id=row["worker_id"],
            attempt=row["attempt"],
            fence=row["fence"],
            query=query,
            request_json=cls._serialize(request),
            identity_snapshot_json=cls._serialize(identity),
            effective_limits_json=cls._serialize(limits),
            payload_schema_version=row["payload_schema_version"],
            state_schema_version=row["state_schema_version"],
            graph_version=row["graph_version"],
            model_policy_version=row["model_policy_version"],
            lease_until=row["lease_until"],
            deadline_at=row["deadline_at"],
        )
