"""Remove legacy global capacity.

Revision ID: a3c05f8b1202
Revises: 0b3cc19e4d3f
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3c05f8b1202"

down_revision: str | Sequence[str] | None = "0b3cc19e4d3f"

branch_labels: str | Sequence[str] | None = None

depends_on: str | Sequence[str] | None = None


def lock_capacity_registry() -> None:
    """Блокирует registry на время переключения схемы."""
    op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    op.execute(
        sa.text(
            """
            LOCK TABLE
                ai_capacity_topology,
                ai_capacity_shard,
                ai_tenant_capacity,
                ai_research_runs
            IN ACCESS EXCLUSIVE MODE
            """
        )
    )


def validate_registry() -> None:
    """Проверяет целостность шардированного registry."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF (
                    SELECT COUNT(*)
                    FROM ai_capacity_topology
                ) <> 1 THEN
                    RAISE EXCEPTION
                        'Invalid capacity topology singleton';
                END IF;

                IF EXISTS (
                    SELECT 1
                    FROM ai_capacity_topology AS topology
                    CROSS JOIN (
                        SELECT
                            COUNT(*) AS shard_count,
                            SUM(max_active) AS max_active,
                            SUM(max_pending_admission)
                                AS max_pending_admission,
                            SUM(max_outstanding)
                                AS max_outstanding
                        FROM ai_capacity_shard
                    ) AS actual
                    WHERE topology.shard_count
                            <> actual.shard_count
                       OR topology.max_active
                            IS DISTINCT FROM actual.max_active
                       OR topology.max_pending_admission
                            IS DISTINCT FROM actual.max_pending_admission
                       OR topology.max_outstanding
                            IS DISTINCT FROM actual.max_outstanding
                ) THEN
                    RAISE EXCEPTION
                        'Shard allocation mismatch';
                END IF;

                IF EXISTS (
                    SELECT 1
                    FROM ai_capacity_shard AS shard
                    CROSS JOIN ai_capacity_topology AS topology
                    WHERE shard.shard_id < 0
                       OR shard.shard_id >= topology.shard_count
                ) THEN
                    RAISE EXCEPTION
                        'Invalid capacity shard identifier';
                END IF;

                IF EXISTS (
                    SELECT 1
                    FROM ai_tenant_capacity AS tenant
                    CROSS JOIN ai_capacity_topology AS topology
                    WHERE tenant.shard_id IS DISTINCT FROM (
                        tenant.tenant_id % topology.shard_count
                    )
                ) THEN
                    RAISE EXCEPTION
                        'Tenant shard mapping mismatch';
                END IF;

                IF EXISTS (
                    SELECT 1
                    FROM ai_tenant_capacity AS tenant
                    FULL OUTER JOIN (
                        SELECT
                            tenant_id,
                            COUNT(*) FILTER (
                                WHERE status = 'accepted'
                            ) AS pending_runs,
                            COUNT(*) FILTER (
                                WHERE status = 'running'
                            ) AS active_runs
                        FROM ai_research_runs
                        WHERE status IN ('accepted', 'running')
                        GROUP BY tenant_id
                    ) AS actual
                        ON actual.tenant_id = tenant.tenant_id
                    WHERE tenant.tenant_id IS NULL
                       OR tenant.pending_runs
                            <> COALESCE(actual.pending_runs, 0)
                       OR tenant.active_runs
                            <> COALESCE(actual.active_runs, 0)
                ) THEN
                    RAISE EXCEPTION
                        'Tenant capacity counters are inconsistent';
                END IF;

                IF EXISTS (
                    SELECT 1
                    FROM ai_capacity_shard AS shard
                    LEFT JOIN (
                        SELECT
                            shard_id,
                            SUM(pending_runs) AS pending_runs,
                            SUM(active_runs) AS active_runs
                        FROM ai_tenant_capacity
                        GROUP BY shard_id
                    ) AS actual
                        ON actual.shard_id = shard.shard_id
                    WHERE shard.pending_runs
                            <> COALESCE(actual.pending_runs, 0)
                       OR shard.active_runs
                            <> COALESCE(actual.active_runs, 0)
                ) THEN
                    RAISE EXCEPTION
                        'Shard capacity counters are inconsistent';
                END IF;
            END;
            $$;
            """
        )
    )


def validate_legacy_capacity() -> None:
    """Проверяет сохранение исходной глобальной ёмкости."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF (
                    SELECT COUNT(*)
                    FROM ai_global_capacity
                ) <> 1 THEN
                    RAISE EXCEPTION
                        'Invalid legacy capacity singleton';
                END IF;

                IF EXISTS (
                    SELECT 1
                    FROM ai_global_capacity AS legacy
                    CROSS JOIN ai_capacity_topology AS topology
                    CROSS JOIN (
                        SELECT
                            SUM(pending_runs) AS pending_runs,
                            SUM(active_runs) AS active_runs
                        FROM ai_capacity_shard
                    ) AS actual
                    WHERE legacy.singleton_id <> 1
                       OR legacy.max_active <> topology.max_active
                       OR legacy.max_pending_admission
                            <> topology.max_pending_admission
                       OR legacy.max_outstanding
                            <> topology.max_outstanding
                       OR legacy.pending_runs
                            IS DISTINCT FROM actual.pending_runs
                       OR legacy.active_runs
                            IS DISTINCT FROM actual.active_runs
                ) THEN
                    RAISE EXCEPTION
                        'Legacy and sharded capacity mismatch';
                END IF;
            END;
            $$;
            """
        )
    )


def upgrade() -> None:
    """Удаляет устаревшую глобальную capacity table."""
    op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    op.execute(
        sa.text(
            """
            LOCK TABLE ai_global_capacity
            IN ACCESS EXCLUSIVE MODE
            """
        )
    )

    lock_capacity_registry()

    validate_registry()

    validate_legacy_capacity()

    op.drop_table(
        "ai_global_capacity",
    )


def downgrade() -> None:
    """Восстанавливает глобальную capacity из shard counters."""
    lock_capacity_registry()

    validate_registry()

    op.create_table(
        "ai_global_capacity",
        sa.Column(
            "singleton_id",
            sa.Integer(),
            nullable=False,
            autoincrement=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "pending_runs",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "active_runs",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "max_active",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "max_pending_admission",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "max_outstanding",
            sa.Integer(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "singleton_id",
            name=op.f("pk_ai_global_capacity"),
        ),
        sa.CheckConstraint(
            "singleton_id = 1",
            name=op.f("ck_ai_global_capacity_singleton_valid"),
        ),
        sa.CheckConstraint(
            """
            pending_runs >= 0
            AND active_runs >= 0
            """,
            name=op.f("ck_ai_global_capacity_counters_non_negative"),
        ),
        sa.CheckConstraint(
            """
            max_active > 0
            AND max_pending_admission > 0
            AND max_outstanding > 0
            AND max_active <= max_outstanding
            AND max_pending_admission <= max_outstanding
            """,
            name=op.f("ck_ai_global_capacity_limits_valid"),
        ),
        sa.CheckConstraint(
            "active_runs <= max_active",
            name=op.f("ck_ai_global_capacity_active_limit"),
        ),
        sa.CheckConstraint(
            """
            pending_runs::bigint + active_runs
                <= max_outstanding
            """,
            name=op.f("ck_ai_global_capacity_outstanding_limit"),
        ),
    )

    op.execute(
        sa.text(
            """
            INSERT INTO ai_global_capacity (
                singleton_id,
                pending_runs,
                active_runs,
                max_active,
                max_pending_admission,
                max_outstanding
            )
            SELECT
                topology.singleton_id,
                actual.pending_runs,
                actual.active_runs,
                topology.max_active,
                topology.max_pending_admission,
                topology.max_outstanding
            FROM ai_capacity_topology AS topology
            CROSS JOIN (
                SELECT
                    SUM(pending_runs) AS pending_runs,
                    SUM(active_runs) AS active_runs
                FROM ai_capacity_shard
            ) AS actual
            WHERE topology.singleton_id = 1
            """
        )
    )

    validate_legacy_capacity()
