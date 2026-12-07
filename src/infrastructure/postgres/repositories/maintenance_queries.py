from sqlalchemy import and_, func, or_, select

from src.domain.research.enums import ResearchStatus
from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
)
from src.infrastructure.postgres.models.ai_run_lease import (
    AiRunLease,
)


def select_maintenance_candidates(
    *,
    batch_size: int,
    max_attempts: int,
):
    """Формирует ограниченную выборку кандидатов Maintenance."""
    run = AiResearchRun

    lease = AiRunLease

    database_now = func.statement_timestamp()

    return (
        select(
            run.run_id,
            run.tenant_id,
        )
        .outerjoin(
            lease,
            lease.run_id == run.run_id,
        )
        .where(
            run.status.in_(
                (
                    ResearchStatus.ACCEPTED,
                    ResearchStatus.RUNNING,
                ),
            ),
            # Не выбираем исследования с незавершённым
            # финансовым учётом для терминальной обработки.
            run.budget_reserved_usd == 0,
            run.budget_unknown_usd == 0,
            run.tokens_reserved == 0,
            run.tokens_unknown == 0,
            run.llm_calls_reserved == 0,
            run.llm_calls_unknown == 0,
            or_(
                # Исследования с истёкшим deadline.
                run.deadline_at <= database_now,
                # Отменённые ожидающие исследования.
                and_(
                    run.status == ResearchStatus.ACCEPTED,
                    run.cancel_requested.is_(True),
                ),
                # Отменённые или исчерпавшие попытки
                # исследования с истёкшим Lease.
                and_(
                    run.status == ResearchStatus.RUNNING,
                    lease.lease_until <= database_now,
                    or_(
                        run.cancel_requested.is_(True),
                        run.attempt >= max_attempts,
                    ),
                ),
            ),
        )
        .order_by(
            run.deadline_at.asc(),
            run.run_id.asc(),
        )
        .limit(batch_size)
    )
