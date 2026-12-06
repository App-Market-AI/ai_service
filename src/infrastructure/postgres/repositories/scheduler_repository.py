from sqlalchemy import text

from src.domain.research.scheduling import (
    SchedulerCandidate,
    SchedulerPolicy,
)
from src.infrastructure.postgres.repositories.base import (
    BaseRepository,
)

FIND_CANDIDATE_SQL = text(
    """
    WITH scheduler_clock AS MATERIALIZED (
        SELECT clock_timestamp() AS now
    ),

    eligible_tenants AS MATERIALIZED (
        SELECT
            tenant.tenant_id,
            tenant.shard_id,
            tenant.weight,
            tenant.virtual_runtime,
            shard.scheduler_vruntime,

            GREATEST(
                tenant.virtual_runtime,
                shard.scheduler_vruntime
                    - CAST(:idle_credit AS NUMERIC),
                0::NUMERIC
            ) AS effective_virtual_runtime

        FROM public.ai_tenant_capacity AS tenant

        JOIN public.ai_capacity_shard AS shard
            ON shard.shard_id = tenant.shard_id

        CROSS JOIN scheduler_clock AS db_clock

        WHERE tenant.pending_runs > 0

          AND tenant.active_runs < tenant.max_active

          AND shard.pending_runs > 0

          AND shard.active_runs < shard.max_active

          AND EXISTS (
              SELECT 1

              FROM public.ai_research_runs AS run

              WHERE run.tenant_id = tenant.tenant_id

                AND run.status = 'accepted'

                AND run.available_at <= db_clock.now

                AND run.deadline_at > db_clock.now

                AND run.cancel_requested = FALSE

                AND run.attempt < :max_attempts
          )

        ORDER BY
            effective_virtual_runtime ASC,
            tenant.tenant_id ASC

        LIMIT 1
    )

    SELECT
        run.run_id,

        tenant.tenant_id,

        tenant.shard_id,

        tenant.weight,

        tenant.virtual_runtime,

        tenant.scheduler_vruntime,

        tenant.effective_virtual_runtime,

        run.max_total_tokens,

        run.attempt,

        run.available_at,

        run.created_at,

        run.deadline_at,

        db_clock.now AS selected_at

    FROM eligible_tenants AS tenant

    CROSS JOIN scheduler_clock AS db_clock

    JOIN LATERAL (
        SELECT
            candidate.run_id,
            candidate.max_total_tokens,
            candidate.attempt,
            candidate.available_at,
            candidate.created_at,
            candidate.deadline_at

        FROM public.ai_research_runs AS candidate

        WHERE candidate.tenant_id = tenant.tenant_id

          AND candidate.status = 'accepted'

          AND candidate.available_at <= db_clock.now

          AND candidate.deadline_at > db_clock.now

          AND candidate.cancel_requested = FALSE

          AND candidate.attempt < :max_attempts

        ORDER BY
            FLOOR(
                EXTRACT(
                    EPOCH FROM (
                        db_clock.now
                        - candidate.available_at
                    )
                ) / CAST(:aging_seconds AS NUMERIC)
            ) DESC,

            candidate.available_at ASC,

            candidate.created_at ASC,

            candidate.run_id ASC

        LIMIT 1
    ) AS run ON TRUE
    """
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
