from sqlalchemy import (
    Integer,
    Numeric,
    bindparam,
    func,
    select,
    true,
)

from src.domain.research import ResearchStatus
from src.domain.research.scheduling import (
    SchedulerCandidate,
    SchedulerPolicy,
)
from src.infrastructure.postgres.models.ai_capacity_shard import (
    AiCapacityShard,
)
from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
)
from src.infrastructure.postgres.models.ai_tenant_capacity import (
    AiTenantCapacity,
)
from src.infrastructure.postgres.repositories.base import (
    BaseRepository,
)

run = AiResearchRun.__table__
tenant = AiTenantCapacity.__table__
shard = AiCapacityShard.__table__


scheduler_clock = (
    select(
        func.clock_timestamp().label("now"),
    )
    .cte("scheduler_clock")
    .prefix_with("MATERIALIZED")
)


effective_vruntime = func.greatest(
    tenant.c.virtual_runtime,
    shard.c.scheduler_vruntime
    - bindparam(
        "idle_credit",
        type_=Numeric(28, 12),
    ),
    0,
).label("effective_virtual_runtime")


eligible_run = (
    select(run.c.run_id)
    .where(
        run.c.tenant_id == tenant.c.tenant_id,
        run.c.status == ResearchStatus.ACCEPTED,
        run.c.available_at <= scheduler_clock.c.now,
        run.c.deadline_at > scheduler_clock.c.now,
        run.c.cancel_requested.is_(False),
        run.c.attempt
        < bindparam(
            "max_attempts",
            type_=Integer,
        ),
    )
    .correlate(
        tenant,
        scheduler_clock,
    )
    .exists()
)


eligible_tenants = (
    select(
        tenant.c.tenant_id,
        tenant.c.shard_id,
        tenant.c.weight,
        tenant.c.virtual_runtime,
        shard.c.scheduler_vruntime,
        effective_vruntime,
    )
    .select_from(
        tenant.join(
            shard,
            shard.c.shard_id == tenant.c.shard_id,
        ).join(
            scheduler_clock,
            true(),
        )
    )
    .where(
        tenant.c.pending_runs > 0,
        tenant.c.active_runs < tenant.c.max_active,
        shard.c.pending_runs > 0,
        shard.c.active_runs < shard.c.max_active,
        eligible_run,
    )
    .order_by(
        effective_vruntime.asc(),
        tenant.c.tenant_id.asc(),
    )
    .limit(1)
    .cte("eligible_tenants")
    .prefix_with("MATERIALIZED")
)


candidate = (
    select(
        run.c.run_id,
        run.c.max_total_tokens,
        run.c.attempt,
        run.c.available_at,
        run.c.created_at,
        run.c.deadline_at,
    )
    .where(
        run.c.tenant_id == eligible_tenants.c.tenant_id,
        run.c.status == ResearchStatus.ACCEPTED,
        run.c.available_at <= scheduler_clock.c.now,
        run.c.deadline_at > scheduler_clock.c.now,
        run.c.cancel_requested.is_(False),
        run.c.attempt
        < bindparam(
            "max_attempts",
            type_=Integer,
        ),
    )
    .order_by(
        func.floor(
            func.extract(
                "epoch",
                scheduler_clock.c.now - run.c.available_at,
            )
            / bindparam(
                "aging_seconds",
                type_=Numeric,
            ),
        ).desc(),
        run.c.available_at.asc(),
        run.c.created_at.asc(),
        run.c.run_id.asc(),
    )
    .limit(1)
    .correlate(
        eligible_tenants,
        scheduler_clock,
    )
    .lateral("candidate")
)


FIND_CANDIDATE_SQL = select(
    candidate.c.run_id,
    eligible_tenants.c.tenant_id,
    eligible_tenants.c.shard_id,
    eligible_tenants.c.weight,
    eligible_tenants.c.virtual_runtime,
    eligible_tenants.c.scheduler_vruntime,
    eligible_tenants.c.effective_virtual_runtime,
    candidate.c.max_total_tokens,
    candidate.c.attempt,
    candidate.c.available_at,
    candidate.c.created_at,
    candidate.c.deadline_at,
    scheduler_clock.c.now.label("selected_at"),
).select_from(
    eligible_tenants.join(
        scheduler_clock,
        true(),
    ).join(
        candidate,
        true(),
    )
)


class SchedulerRepository(BaseRepository):
    """Выбирает исследования с учётом fair-share scheduling."""

    async def find_candidate(
        self,
        *,
        policy: SchedulerPolicy,
    ) -> SchedulerCandidate | None:
        """Выбирает tenant и исследование в одном SQL snapshot."""
        self._require_transaction()

        result = await self._session.execute(
            FIND_CANDIDATE_SQL,
            {
                "idle_credit": policy.idle_credit,
                "max_attempts": policy.max_attempts,
                "aging_seconds": policy.aging_seconds,
            },
        )

        row = result.mappings().one_or_none()

        if row is None:
            return None

        return SchedulerCandidate(
            run_id=row["run_id"],
            tenant_id=row["tenant_id"],
            shard_id=row["shard_id"],
            weight=row["weight"],
            virtual_runtime=row["virtual_runtime"],
            scheduler_vruntime=row["scheduler_vruntime"],
            effective_virtual_runtime=(row["effective_virtual_runtime"]),
            max_total_tokens=row["max_total_tokens"],
            attempt=row["attempt"],
            available_at=row["available_at"],
            created_at=row["created_at"],
            deadline_at=row["deadline_at"],
            selected_at=row["selected_at"],
        )
