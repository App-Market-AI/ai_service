import json
from datetime import timedelta
from decimal import Decimal
from typing import Any

from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
    ResultKind,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import (
    EffectiveLimits,
    ResearchLimits,
)
from src.domain.research.models import (
    ResearchBudget,
    ResearchLease,
    ResearchRequest,
    ResearchResult,
    ResearchRun,
    ResearchUsage,
    ResourceReservation,
)
from src.domain.research.persistence_errors import (
    ResearchDataIntegrityError,
)
from src.domain.research.validation import canonical_money
from src.infrastructure.postgres.models import (
    AiResearchRun,
    AiRunLease,
    AiRunResult,
)


def map_research_lease(
    *,
    row: AiResearchRun,
    lease_row: AiRunLease | None,
) -> ResearchLease | None:
    """Восстанавливает Lease из отдельного хранилища."""
    if row.status != "running":
        if lease_row is not None:
            raise ValueError("Non-running research contains a lease")

        return None

    if lease_row is None:
        raise ValueError("Running research has no lease")

    if lease_row.run_id != row.run_id:
        raise ValueError("Lease belongs to another research")

    if lease_row.fence != row.fence:
        raise ValueError("Research and lease fencing tokens differ")

    if lease_row.lease_until > row.deadline_at:
        raise ValueError("Lease exceeds research deadline")

    return ResearchLease(
        worker_id=lease_row.worker_id,
        fence=lease_row.fence,
        expires_at=lease_row.lease_until,
    )


class ResearchMapper:
    """Преобразует доменные модели и PostgreSQL ORM."""

    @staticmethod
    def _serialize_json(
        value: dict[str, Any],
    ) -> str:
        """Создаёт детерминированное представление JSON."""
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

    @staticmethod
    def requested_limits_from_json(
        payload: dict[str, Any],
    ) -> ResearchLimits:
        """Восстанавливает клиентские ограничения."""
        max_cost = payload["max_cost_usd"]

        return ResearchLimits(
            max_cost_usd=(Decimal(max_cost) if max_cost is not None else None),
            max_tool_calls=payload["max_tool_calls"],
            deadline_seconds=payload["deadline_seconds"],
            max_total_tokens=payload["max_total_tokens"],
        )

    @staticmethod
    def effective_limits_from_row(
        row: AiResearchRun,
    ) -> EffectiveLimits:
        """Восстанавливает фактически разрешённые лимиты."""
        payload = row.effective_limits

        limits = EffectiveLimits(
            max_cost_usd=row.budget_limit_usd,
            max_tool_calls=row.max_tool_calls,
            deadline_seconds=payload["deadline_seconds"],
            max_total_tokens=row.max_total_tokens,
            max_llm_calls=row.max_llm_calls,
        )

        if limits.to_dict() != payload:
            raise ResearchDataIntegrityError("Effective limits snapshot mismatch")

        return limits

    @classmethod
    def request_from_row(
        cls,
        row: AiResearchRun,
    ) -> ResearchRequest:
        """Восстанавливает неизменяемый запрос исследования."""
        identity = ResearchIdentity(
            tenant_id=row.tenant_id,
            user_id=row.user_id,
        )

        expected_identity = {
            "tenant_id": str(identity.tenant_id),
            "user_id": str(identity.user_id),
        }

        if row.identity_snapshot != expected_identity:
            raise ResearchDataIntegrityError("Research identity snapshot mismatch")

        return ResearchRequest(
            request_id=row.request_id,
            identity=identity,
            query=row.request["query"],
            requested_limits=(
                cls.requested_limits_from_json(
                    row.request["limits"],
                )
            ),
            effective_limits=(cls.effective_limits_from_row(row)),
            payload_hash=bytes(row.payload_hash),
            payload_schema_version=(row.payload_schema_version),
        )

    @staticmethod
    def budget_from_row(
        row: AiResearchRun,
        limits: EffectiveLimits,
    ) -> ResearchBudget:
        """Восстанавливает бюджет и ресурсные резервы."""
        return ResearchBudget(
            limits=limits,
            usage=ResearchUsage(
                cost_usd=row.budget_spent_usd,
                tokens_in=row.tokens_in,
                tokens_out=row.tokens_out,
                llm_calls=row.llm_calls,
                tool_calls=row.tool_calls,
                estimated=row.usage_estimated,
                usage_version=row.usage_version,
            ),
            inflight=ResourceReservation(
                cost_usd=row.budget_reserved_usd,
                tokens=row.tokens_reserved,
                llm_calls=row.llm_calls_reserved,
            ),
            unknown=ResourceReservation(
                cost_usd=row.budget_unknown_usd,
                tokens=row.tokens_unknown,
                llm_calls=row.llm_calls_unknown,
            ),
            overrun=row.budget_overrun,
        )

    @staticmethod
    def lease_from_row(
        row: AiResearchRun,
        lease_row: AiRunLease | None,
    ) -> ResearchLease | None:
        """Восстанавливает Worker Lease из отдельной ORM-модели."""
        if row.status != ResearchStatus.RUNNING:
            if lease_row is not None:
                raise ResearchDataIntegrityError("Non-running research contains lease")

            return None

        if lease_row is None:
            raise ResearchDataIntegrityError("Running research has no lease")

        if lease_row.run_id != row.run_id:
            raise ResearchDataIntegrityError("Lease belongs to another research")

        if lease_row.fence != row.fence:
            raise ResearchDataIntegrityError("Research and lease fencing tokens differ")

        if lease_row.lease_until > row.deadline_at:
            raise ResearchDataIntegrityError("Lease exceeds research deadline")

        if lease_row.heartbeat_at >= lease_row.lease_until:
            raise ResearchDataIntegrityError("Invalid lease heartbeat timestamp")

        return ResearchLease(
            worker_id=lease_row.worker_id,
            fence=lease_row.fence,
            expires_at=lease_row.lease_until,
        )

    @classmethod
    def result_from_row(
        cls,
        row: AiResearchRun,
        result_row: AiRunResult | None,
    ) -> ResearchResult | None:
        """Восстанавливает терминальный результат."""
        if not row.status.is_terminal:
            if result_row is not None:
                raise ResearchDataIntegrityError("Non-terminal run contains result")

            return None

        if result_row is None:
            raise ResearchDataIntegrityError("Terminal research result is missing")

        if result_row.usage_version != row.usage_version:
            raise ResearchDataIntegrityError("Terminal usage version mismatch")

        return ResearchResult(
            status=row.status,
            result_kind=(
                ResultKind(row.result_kind) if row.result_kind is not None else None
            ),
            error_code=(
                ResearchErrorCode(row.error_code)
                if row.error_code is not None
                else None
            ),
            answer_json=(
                cls._serialize_json(result_row.answer)
                if result_row.answer is not None
                else None
            ),
            warnings=tuple(result_row.warnings),
        )

    @classmethod
    def to_domain(
        cls,
        row: AiResearchRun,
        result_row: AiRunResult | None = None,
        *,
        lease_row: AiRunLease | None,
    ) -> ResearchRun:
        """Преобразует сохранённый Run в доменную модель."""
        try:
            request = cls.request_from_row(row)

            budget = cls.budget_from_row(
                row,
                request.effective_limits,
            )

            if row.cancel_requested != (row.cancel_requested_at is not None):
                raise ResearchDataIntegrityError("Research cancellation state mismatch")

            result = cls.result_from_row(
                row,
                result_row,
            )

            lease = cls.lease_from_row(
                row,
                lease_row,
            )

            return ResearchRun(
                run_id=row.run_id,
                request=request,
                budget=budget,
                status=row.status,
                created_at=row.created_at,
                available_at=row.available_at,
                deadline_at=row.deadline_at,
                graph_version=row.graph_version,
                state_schema_version=row.state_schema_version,
                model_policy_version=row.model_policy_version,
                attempt=row.attempt,
                fence=row.fence,
                lease=lease,
                started_at=row.started_at,
                finished_at=row.finished_at,
                cancel_requested_at=row.cancel_requested_at,
                result=result,
                event_seq=row.event_seq,
            )

        except ResearchDataIntegrityError:
            raise

        except (
            ValueError,
            TypeError,
            KeyError,
            ArithmeticError,
        ) as exc:
            raise ResearchDataIntegrityError(
                "Invalid persisted research snapshot"
            ) from exc

    @staticmethod
    def apply_budget(
        row: AiResearchRun,
        budget: ResearchBudget,
    ) -> None:
        """Обновляет агрегированные ресурсные счётчики."""
        row.budget_spent_usd = budget.usage.cost_usd

        row.budget_reserved_usd = budget.inflight.cost_usd

        row.budget_unknown_usd = budget.unknown.cost_usd

        row.tokens_in = budget.usage.tokens_in
        row.tokens_out = budget.usage.tokens_out

        row.tokens_reserved = budget.inflight.tokens
        row.tokens_unknown = budget.unknown.tokens

        row.llm_calls = budget.usage.llm_calls

        row.llm_calls_reserved = budget.inflight.llm_calls

        row.llm_calls_unknown = budget.unknown.llm_calls

        row.tool_calls = budget.usage.tool_calls

        row.budget_overrun = budget.overrun

        row.usage_estimated = budget.usage.estimated

        row.usage_version = budget.usage.usage_version

    @classmethod
    def apply_mutable_state(
        cls,
        row: AiResearchRun,
        run: ResearchRun,
        *,
        retention_days: int,
    ) -> None:
        """Переносит изменяемое состояние Domain в ORM."""
        row.status = run.status

        row.result_kind = (
            run.result.result_kind.value
            if run.result is not None and run.result.result_kind is not None
            else None
        )

        row.error_code = (
            run.result.error_code.value
            if run.result is not None and run.result.error_code is not None
            else None
        )

        row.attempt = run.attempt
        row.fence = run.fence

        row.available_at = run.available_at

        row.started_at = run.started_at
        row.finished_at = run.finished_at

        row.cancel_requested = run.cancel_requested
        row.cancel_requested_at = run.cancel_requested_at

        row.event_seq = run.event_seq

        if run.finished_at is None:
            row.expires_at = None

        elif row.expires_at is None:
            row.expires_at = run.finished_at + timedelta(days=retention_days)

        cls.apply_budget(
            row,
            run.budget,
        )

    @classmethod
    def to_orm(
        cls,
        run: ResearchRun,
        *,
        retention_days: int,
    ) -> AiResearchRun:
        """Создаёт ORM-запись нового исследования."""
        limits = run.request.effective_limits

        row = AiResearchRun(
            run_id=run.run_id,
            tenant_id=run.tenant_id,
            user_id=run.user_id,
            request_id=run.request_id,
            payload_hash=run.request.payload_hash,
            payload_schema_version=(run.request.payload_schema_version),
            request={
                "query": run.request.query,
                "limits": (run.request.requested_limits.canonical_dict()),
            },
            identity_snapshot={
                "tenant_id": str(run.tenant_id),
                "user_id": str(run.user_id),
            },
            effective_limits=limits.to_dict(),
            budget_limit_usd=limits.max_cost_usd,
            max_total_tokens=limits.max_total_tokens,
            max_llm_calls=limits.max_llm_calls,
            max_tool_calls=limits.max_tool_calls,
            graph_version=run.graph_version,
            state_schema_version=(run.state_schema_version),
            model_policy_version=(run.model_policy_version),
            created_at=run.created_at,
            deadline_at=run.deadline_at,
        )

        cls.apply_mutable_state(
            row,
            run,
            retention_days=retention_days,
        )

        return row

    @staticmethod
    def usage_to_dict(
        budget: ResearchBudget,
    ) -> dict[str, Any]:
        """Создаёт terminal snapshot расхода ресурсов."""
        return {
            "tokens_in": budget.usage.tokens_in,
            "tokens_out": budget.usage.tokens_out,
            "cost_usd": canonical_money(
                budget.usage.cost_usd,
            ),
            "llm_calls": budget.usage.llm_calls,
            "tool_calls": budget.usage.tool_calls,
            "unknown_reserved_usd": canonical_money(
                budget.unknown.cost_usd,
            ),
            "unknown_reserved_tokens": (budget.unknown.tokens),
            "estimated": budget.usage.estimated,
            "usage_version": (budget.usage.usage_version),
        }
