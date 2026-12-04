"""Added AiGlobalCapacity, AiTenantCapacity tables

Revision ID: ac7354da548c
Revises: 848e0a151030
Create Date: 2026-12-05 01:27:16.768738

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "ac7354da548c"
down_revision: str | Sequence[str] | None = "848e0a151030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# ============================================================
# Constants
# ============================================================

TENANT_TABLE = "ai_tenant_capacity"
GLOBAL_TABLE = "ai_global_capacity"
LEGACY_TABLE = "ai_tenant_slots"
RESEARCH_TABLE = "ai_research_runs"

SCHEDULER_INDEX = "ai_tenant_capacity_scheduler_idx"


# ============================================================
# Common capacity columns
# ============================================================


def capacity_columns() -> tuple[sa.Column, ...]:
    """Возвращает общий набор колонок Capacity Registry."""
    return (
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
    )


# ============================================================
# Common capacity constraints
# ============================================================


def capacity_constraints(
    table_name: str,
) -> tuple[sa.CheckConstraint, ...]:
    """Возвращает общие ограничения Capacity Registry."""
    return (
        sa.CheckConstraint(
            """
            pending_runs >= 0
            AND active_runs >= 0
            """,
            name=op.f(f"ck_{table_name}_counters_non_negative"),
        ),
        sa.CheckConstraint(
            """
            max_active > 0
            AND max_pending_admission > 0
            AND max_outstanding > 0
            AND max_active <= max_outstanding
            AND max_pending_admission <= max_outstanding
            """,
            name=op.f(f"ck_{table_name}_limits_valid"),
        ),
        sa.CheckConstraint(
            "active_runs <= max_active",
            name=op.f(f"ck_{table_name}_active_limit"),
        ),
        sa.CheckConstraint(
            """
            pending_runs::bigint + active_runs
                <= max_outstanding
            """,
            name=op.f(f"ck_{table_name}_outstanding_limit"),
        ),
    )


# ============================================================
# Migration guards
# ============================================================


def lock_legacy_tables() -> None:
    """Блокирует исходные таблицы на время миграции."""
    op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    op.execute(
        sa.text(
            """
            LOCK TABLE
                ai_tenant_slots,
                ai_research_runs
            IN ACCESS EXCLUSIVE MODE
            """
        )
    )


def validate_legacy_slots() -> None:
    """Запрещает удаление legacy-слотов без переноса identity."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM ai_tenant_slots
                    LIMIT 1
                ) THEN
                    RAISE EXCEPTION
                        'Legacy tenant slots require explicit identity mapping';
                END IF;
            END;
            $$;
            """
        )
    )


# ============================================================
# Tenant capacity
# ============================================================


def create_tenant_capacity() -> None:
    """Создаёт таблицу управления ёмкостью отдельных tenants."""
    op.create_table(
        TENANT_TABLE,
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            nullable=False,
            autoincrement=False,
        ),
        *capacity_columns(),
        sa.Column(
            "weight",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "virtual_runtime",
            sa.Numeric(
                precision=28,
                scale=12,
            ),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id",
            name=op.f("pk_ai_tenant_capacity"),
        ),
        *capacity_constraints(TENANT_TABLE),
        sa.CheckConstraint(
            "tenant_id > 0",
            name=op.f("ck_ai_tenant_capacity_tenant_positive"),
        ),
        sa.CheckConstraint(
            "weight BETWEEN 1 AND 10",
            name=op.f("ck_ai_tenant_capacity_weight_valid"),
        ),
        sa.CheckConstraint(
            """
            virtual_runtime >= 0
            AND virtual_runtime <> 'NaN'::numeric
            """,
            name=op.f("ck_ai_tenant_capacity_virtual_runtime_valid"),
        ),
    )


def create_scheduler_index() -> None:
    """Создаёт partial index для будущего Fair Scheduler."""
    op.create_index(
        SCHEDULER_INDEX,
        TENANT_TABLE,
        [
            "virtual_runtime",
            "tenant_id",
        ],
        unique=False,
        postgresql_where=sa.text(
            """
            pending_runs > 0
            AND active_runs < max_active
            """
        ),
    )


# ============================================================
# Global capacity
# ============================================================


def create_global_capacity() -> None:
    """Создаёт таблицу глобальной ёмкости AI Service."""
    op.create_table(
        GLOBAL_TABLE,
        sa.Column(
            "singleton_id",
            sa.Integer(),
            nullable=False,
            autoincrement=False,
            server_default=sa.text("1"),
        ),
        *capacity_columns(),
        sa.PrimaryKeyConstraint(
            "singleton_id",
            name=op.f("pk_ai_global_capacity"),
        ),
        sa.CheckConstraint(
            "singleton_id = 1",
            name=op.f("ck_ai_global_capacity_singleton_valid"),
        ),
    )


# ============================================================
# Backfill
# ============================================================


def backfill_tenant_capacity() -> None:
    """Восстанавливает tenant counters из фактических Run."""
    op.execute(
        sa.text(
            """
            INSERT INTO ai_tenant_capacity (
                tenant_id,
                pending_runs,
                active_runs,
                max_active,
                max_pending_admission,
                max_outstanding,
                weight,
                virtual_runtime
            )
            SELECT
                tenant_id,

                COUNT(*) FILTER (
                    WHERE status = 'accepted'
                ),

                COUNT(*) FILTER (
                    WHERE status = 'running'
                ),

                5,
                20,
                25,
                1,
                0

            FROM ai_research_runs

            GROUP BY tenant_id
            """
        )
    )


def initialize_global_capacity() -> None:
    """Создаёт обязательную глобальную singleton-запись."""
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
                1,

                COUNT(*) FILTER (
                    WHERE status = 'accepted'
                ),

                COUNT(*) FILTER (
                    WHERE status = 'running'
                ),

                200,
                1000,
                1200

            FROM ai_research_runs
            """
        )
    )


# ============================================================
# Migration validation
# ============================================================


def validate_capacity_registry() -> None:
    """Проверяет согласованность capacity после backfill."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                -- Проверяем наличие обязательной глобальной строки.
                IF (
                    SELECT COUNT(*)
                    FROM ai_global_capacity
                ) <> 1 THEN
                    RAISE EXCEPTION
                        'Global capacity singleton initialization failed';
                END IF;

                -- Проверяем согласованность глобальных счётчиков.
                IF EXISTS (
                    SELECT 1
                    FROM ai_global_capacity AS capacity
                    CROSS JOIN (
                        SELECT
                            COUNT(*) FILTER (
                                WHERE status = 'accepted'
                            ) AS pending_runs,

                            COUNT(*) FILTER (
                                WHERE status = 'running'
                            ) AS active_runs

                        FROM ai_research_runs
                    ) AS actual

                    WHERE capacity.singleton_id <> 1

                       OR capacity.pending_runs
                           <> actual.pending_runs

                       OR capacity.active_runs
                           <> actual.active_runs
                ) THEN
                    RAISE EXCEPTION
                        'Global capacity counters are inconsistent';
                END IF;

                -- Проверяем согласованность tenant counters.
                IF EXISTS (
                    SELECT 1

                    FROM ai_tenant_capacity AS capacity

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

                        GROUP BY tenant_id
                    ) AS actual
                        ON actual.tenant_id = capacity.tenant_id

                    WHERE capacity.tenant_id IS NULL

                       OR actual.tenant_id IS NULL

                       OR capacity.pending_runs
                           <> actual.pending_runs

                       OR capacity.active_runs
                           <> actual.active_runs
                ) THEN
                    RAISE EXCEPTION
                        'Tenant capacity counters are inconsistent';
                END IF;
            END;
            $$;
            """
        )
    )


# ============================================================
# Downgrade guards
# ============================================================


def lock_capacity_tables() -> None:
    """Блокирует Capacity Registry перед downgrade."""
    op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    op.execute(
        sa.text(
            """
            LOCK TABLE
                ai_global_capacity,
                ai_tenant_capacity,
                ai_research_runs
            IN ACCESS EXCLUSIVE MODE
            """
        )
    )


def validate_downgrade() -> None:
    """Запрещает downgrade, приводящий к потере данных."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                -- Запрещаем удаление registry при наличии Run.
                IF EXISTS (
                    SELECT 1
                    FROM ai_research_runs
                    LIMIT 1
                ) THEN
                    RAISE EXCEPTION
                        'Unsafe capacity registry downgrade: research runs exist';
                END IF;

                -- Запрещаем потерю tenant identity и настроек.
                IF EXISTS (
                    SELECT 1
                    FROM ai_tenant_capacity
                    LIMIT 1
                ) THEN
                    RAISE EXCEPTION
                        'Unsafe capacity registry downgrade: tenant capacity exists';
                END IF;

                -- Проверяем наличие глобального singleton.
                IF (
                    SELECT COUNT(*)
                    FROM ai_global_capacity
                ) <> 1 THEN
                    RAISE EXCEPTION
                        'Unsafe capacity registry downgrade: invalid global singleton';
                END IF;

                -- Запрещаем потерю изменённых глобальных лимитов.
                IF EXISTS (
                    SELECT 1
                    FROM ai_global_capacity

                    WHERE singleton_id <> 1

                       OR pending_runs <> 0

                       OR active_runs <> 0

                       OR max_active <> 200

                       OR max_pending_admission <> 1000

                       OR max_outstanding <> 1200
                ) THEN
                    RAISE EXCEPTION
                        'Unsafe capacity registry downgrade: global capacity was modified';
                END IF;
            END;
            $$;
            """
        )
    )


def restore_legacy_slots() -> None:
    """Восстанавливает исходную таблицу ai_tenant_slots."""
    op.create_table(
        LEGACY_TABLE,
        sa.Column(
            "tenant_id",
            sa.UUID(),
            nullable=False,
        ),
        sa.Column(
            "active_runs",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "max_runs",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("5"),
        ),
        sa.CheckConstraint(
            "active_runs >= 0",
            name=op.f("ck_ai_tenant_slots_active_runs_non_negative"),
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id",
            name=op.f("pk_ai_tenant_slots"),
        ),
    )


# ============================================================
# Upgrade
# ============================================================


def upgrade() -> None:
    """Создаёт Capacity Registry версии V2."""
    # Блокируем таблицы и защищаем существующие данные.
    lock_legacy_tables()
    validate_legacy_slots()

    # Создаём новые таблицы и необходимые ограничения.
    create_tenant_capacity()
    create_global_capacity()

    # Восстанавливаем счётчики из Research Registry.
    backfill_tenant_capacity()
    initialize_global_capacity()

    # Проверяем согласованность перенесённых данных.
    validate_capacity_registry()

    # Создаём индекс для будущего Scheduler.
    create_scheduler_index()

    # Удаляем устаревшую таблицу только после успешного backfill.
    op.drop_table(LEGACY_TABLE)


# ============================================================
# Downgrade
# ============================================================


def downgrade() -> None:
    """Восстанавливает предыдущую схему Capacity Registry."""
    # Блокируем таблицы и проверяем безопасность отката.
    lock_capacity_tables()
    validate_downgrade()

    # Восстанавливаем исходную таблицу.
    restore_legacy_slots()

    # Удаляем индекс Scheduler.
    op.drop_index(
        SCHEDULER_INDEX,
        table_name=TENANT_TABLE,
    )

    # Удаляем таблицы Capacity Registry V2.
    op.drop_table(TENANT_TABLE)
    op.drop_table(GLOBAL_TABLE)
