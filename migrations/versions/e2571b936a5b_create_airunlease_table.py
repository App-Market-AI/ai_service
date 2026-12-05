"""Create AiRunLease table

Revision ID: e2571b936a5b
Revises: a3c05f8b1202
Create Date: 2026-12-06 07:34:53.313289

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e2571b936a5b"
down_revision: str | Sequence[str] | None = "a3c05f8b1202"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LEASE_TABLE = "ai_run_leases"

RESEARCH_TABLE = "ai_research_runs"

LEASE_EXPIRATION_INDEX = "ai_run_leases_expiration_idx"


def lock_research_registry() -> None:
    """Блокирует изменения ResearchRun во время миграции."""
    op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    op.execute(
        sa.text(
            """
            LOCK TABLE ai_research_runs
            IN ACCESS EXCLUSIVE MODE
            """
        )
    )


def validate_legacy_leases() -> None:
    """Проверяет согласованность существующих Worker Lease."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                -- RUNNING должен иметь корректного владельца.
                IF EXISTS (
                    SELECT 1
                    FROM ai_research_runs
                    WHERE status = 'running'
                      AND (
                          worker_id IS NULL
                          OR char_length(btrim(worker_id)) = 0
                          OR char_length(worker_id) > 128
                          OR lease_until IS NULL
                          OR fence <= 0
                          OR attempt <= 0
                          OR started_at IS NULL
                          OR lease_until <= started_at
                          OR lease_until > deadline_at
                      )
                ) THEN
                    RAISE EXCEPTION
                        'Invalid legacy running lease';
                END IF;

                -- Остальные состояния не должны иметь владельца.
                IF EXISTS (
                    SELECT 1
                    FROM ai_research_runs
                    WHERE status <> 'running'
                      AND (
                          worker_id IS NOT NULL
                          OR lease_until IS NOT NULL
                      )
                ) THEN
                    RAISE EXCEPTION
                        'Non-running research has a legacy lease';
                END IF;
            END;
            $$;
            """
        )
    )


def create_lease_table() -> None:
    """Создаёт узкую таблицу Worker Lease."""
    op.create_table(
        LEASE_TABLE,
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "worker_id",
            sa.String(length=128),
            nullable=False,
        ),
        sa.Column(
            "fence",
            sa.BigInteger(),
            nullable=False,
        ),
        sa.Column(
            "lease_until",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "heartbeat_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "run_id",
            name=op.f("pk_ai_run_leases"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["ai_research_runs.run_id"],
            ondelete="CASCADE",
            name=op.f("fk_ai_run_leases_run_id_ai_research_runs"),
        ),
        sa.CheckConstraint(
            "fence > 0",
            name=op.f("ck_ai_run_leases_fence_positive"),
        ),
        sa.CheckConstraint(
            """
            char_length(worker_id) BETWEEN 1 AND 128
            AND char_length(btrim(worker_id)) > 0
            """,
            name=op.f("ck_ai_run_leases_worker_id_valid"),
        ),
        sa.CheckConstraint(
            "heartbeat_at < lease_until",
            name=op.f("ck_ai_run_leases_heartbeat_before_expiration"),
        ),
        postgresql_with={
            "fillfactor": "70",
        },
    )


def backfill_leases() -> None:
    """Переносит существующие Lease работающих исследований."""
    op.execute(
        sa.text(
            """
            INSERT INTO ai_run_leases (
                run_id,
                worker_id,
                fence,
                lease_until,
                heartbeat_at
            )
            SELECT
                run_id,
                worker_id,
                fence,
                lease_until,
                started_at
            FROM ai_research_runs
            WHERE status = 'running'
            """
        )
    )


def create_lease_indexes() -> None:
    """Создаёт индекс для поиска истёкших Lease."""
    op.create_index(
        LEASE_EXPIRATION_INDEX,
        LEASE_TABLE,
        [
            "lease_until",
            "run_id",
        ],
        unique=False,
    )


def validate_migrated_leases() -> None:
    """Проверяет соответствие новых Lease исходному registry."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                -- Каждый RUNNING должен иметь Lease.
                IF EXISTS (
                    SELECT 1
                    FROM ai_research_runs AS run
                    LEFT JOIN ai_run_leases AS lease
                        ON lease.run_id = run.run_id
                    WHERE run.status = 'running'
                      AND lease.run_id IS NULL
                ) THEN
                    RAISE EXCEPTION
                        'Running research is missing a lease';
                END IF;

                -- Lease должна соответствовать состоянию Run.
                IF EXISTS (
                    SELECT 1
                    FROM ai_run_leases AS lease
                    JOIN ai_research_runs AS run
                        ON run.run_id = lease.run_id
                    WHERE run.status <> 'running'
                       OR lease.worker_id
                            IS DISTINCT FROM run.worker_id
                       OR lease.fence
                            IS DISTINCT FROM run.fence
                       OR lease.lease_until
                            IS DISTINCT FROM run.lease_until
                       OR lease.lease_until > run.deadline_at
                ) THEN
                    RAISE EXCEPTION
                        'Migrated lease does not match research';
                END IF;
            END;
            $$;
            """
        )
    )


def validate_downgrade() -> None:
    """Запрещает удаление изменённых Worker Lease."""
    validate_legacy_leases()

    validate_migrated_leases()

    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM ai_run_leases AS lease
                    JOIN ai_research_runs AS run
                        ON run.run_id = lease.run_id
                    WHERE lease.heartbeat_at
                        IS DISTINCT FROM run.started_at
                ) THEN
                    RAISE EXCEPTION
                        'Unsafe downgrade: heartbeat data changed';
                END IF;
            END;
            $$;
            """
        )
    )


def upgrade() -> None:
    """Создаёт отдельное хранилище Worker Lease."""
    lock_research_registry()

    validate_legacy_leases()

    create_lease_table()

    backfill_leases()

    create_lease_indexes()

    validate_migrated_leases()


def downgrade() -> None:
    """Безопасно удаляет отдельное хранилище Worker Lease."""
    lock_research_registry()

    op.execute(
        sa.text(
            """
            LOCK TABLE ai_run_leases
            IN ACCESS EXCLUSIVE MODE
            """
        )
    )

    validate_downgrade()

    op.drop_index(
        LEASE_EXPIRATION_INDEX,
        table_name=LEASE_TABLE,
    )

    op.drop_table(
        LEASE_TABLE,
    )
