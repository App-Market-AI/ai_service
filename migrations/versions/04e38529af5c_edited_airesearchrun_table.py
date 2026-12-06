"""Edited AiResearchRun table

Revision ID: 04e38529af5c
Revises: e2571b936a5b
Create Date: 2026-12-06 08:08:27.927965

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "04e38529af5c"
down_revision: str | Sequence[str] | None = "e2571b936a5b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


RESEARCH_TABLE = "ai_research_runs"

LEGACY_CONSTRAINT = "ck_ai_research_runs_lease_consistency"

RUNNING_CONSTRAINT = "ck_ai_research_runs_running_state_valid"

LEGACY_INDEX = "ai_runs_lease_idx"


def lock_registry() -> None:
    """Блокирует ResearchRun и Lease на время миграции."""
    op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    op.execute(
        sa.text(
            """
            LOCK TABLE
                ai_research_runs,
                ai_run_leases
            IN ACCESS EXCLUSIVE MODE
            """
        )
    )


def validate_registry() -> None:
    """Проверяет целостность отдельного Lease Registry."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM ai_research_runs AS run
                    LEFT JOIN ai_run_leases AS lease
                        ON lease.run_id = run.run_id
                    WHERE (
                        run.status = 'running'
                        AND (
                            lease.run_id IS NULL
                            OR run.attempt <= 0
                            OR run.fence <= 0
                            OR run.started_at IS NULL
                            OR lease.fence
                                IS DISTINCT FROM run.fence
                            OR lease.lease_until > run.deadline_at
                        )
                    )
                    OR (
                        run.status <> 'running'
                        AND lease.run_id IS NOT NULL
                    )
                ) THEN
                    RAISE EXCEPTION
                        'Research lease registry is inconsistent';
                END IF;
            END;
            $$;
            """
        )
    )


def validate_legacy_registry() -> None:
    """Проверяет соответствие старых и новых Lease-данных."""
    validate_registry()

    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM ai_research_runs AS run
                    LEFT JOIN ai_run_leases AS lease
                        ON lease.run_id = run.run_id
                    WHERE (
                        run.status = 'running'
                        AND (
                            run.worker_id
                                IS DISTINCT FROM lease.worker_id
                            OR run.lease_until
                                IS DISTINCT FROM lease.lease_until
                        )
                    )
                    OR (
                        run.status <> 'running'
                        AND (
                            run.worker_id IS NOT NULL
                            OR run.lease_until IS NOT NULL
                        )
                    )
                ) THEN
                    RAISE EXCEPTION
                        'Legacy and current lease data differ';
                END IF;
            END;
            $$;
            """
        )
    )


def upgrade() -> None:
    """Переключает registry на отдельное хранилище Lease."""
    lock_registry()

    validate_legacy_registry()

    op.drop_index(
        LEGACY_INDEX,
        table_name=RESEARCH_TABLE,
    )

    op.drop_constraint(
        op.f(LEGACY_CONSTRAINT),
        RESEARCH_TABLE,
        type_="check",
    )

    op.create_check_constraint(
        op.f(RUNNING_CONSTRAINT),
        RESEARCH_TABLE,
        """
        status <> 'running'
        OR (
            started_at IS NOT NULL
            AND attempt > 0
            AND fence > 0
        )
        """,
    )

    op.drop_column(
        RESEARCH_TABLE,
        "worker_id",
    )

    op.drop_column(
        RESEARCH_TABLE,
        "lease_until",
    )

    validate_registry()


def downgrade() -> None:
    """Восстанавливает legacy Lease-колонки из текущих данных."""
    lock_registry()

    validate_registry()

    op.add_column(
        RESEARCH_TABLE,
        sa.Column(
            "worker_id",
            sa.Text(),
            nullable=True,
        ),
    )

    op.add_column(
        RESEARCH_TABLE,
        sa.Column(
            "lease_until",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    op.execute(
        sa.text(
            """
            UPDATE ai_research_runs AS run
            SET
                worker_id = lease.worker_id,
                lease_until = lease.lease_until
            FROM ai_run_leases AS lease
            WHERE run.run_id = lease.run_id
            """
        )
    )

    op.create_check_constraint(
        op.f(LEGACY_CONSTRAINT),
        RESEARCH_TABLE,
        """
        (
            status = 'running'
            AND worker_id IS NOT NULL
            AND length(btrim(worker_id)) BETWEEN 1 AND 128
            AND lease_until IS NOT NULL
            AND lease_until <= deadline_at
            AND started_at IS NOT NULL
            AND attempt > 0
        )
        OR
        (
            status <> 'running'
            AND worker_id IS NULL
            AND lease_until IS NULL
        )
        """,
    )

    op.create_index(
        LEGACY_INDEX,
        RESEARCH_TABLE,
        [
            "lease_until",
            "run_id",
        ],
        unique=False,
        postgresql_where=sa.text("status = 'running'"),
    )

    op.drop_constraint(
        op.f(RUNNING_CONSTRAINT),
        RESEARCH_TABLE,
        type_="check",
    )

    validate_legacy_registry()
