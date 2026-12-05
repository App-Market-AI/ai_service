"""Added AiCapacityShard, AiCapacityTopology tables and edited AiTenantCapacity table

Revision ID: 0b3cc19e4d3f
Revises: 6c3521ce2a0d
Create Date: 2026-12-06 05:48:22.067078

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0b3cc19e4d3f"
down_revision: str | Sequence[str] | None = "6c3521ce2a0d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GLOBAL_TABLE = "ai_global_capacity"

TOPOLOGY_TABLE = "ai_capacity_topology"

SHARD_TABLE = "ai_capacity_shard"

TENANT_TABLE = "ai_tenant_capacity"

SHARD_COUNT = 8

SHARD_INDEX = "ai_tenant_capacity_shard_idx"

SHARD_SCHEDULER_INDEX = "ai_tenant_capacity_shard_scheduler_idx"

SHARD_FOREIGN_KEY = "fk_ai_tenant_capacity_shard_id_ai_capacity_shard"


def lock_legacy_tables() -> None:
    """Блокирует исходный registry на время миграции."""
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


def validate_legacy_registry() -> None:
    """Проверяет согласованность существующих capacity counters."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                -- Проверяем наличие глобальной singleton-записи.
                IF (
                    SELECT COUNT(*)
                    FROM ai_global_capacity
                ) <> 1 THEN
                    RAISE EXCEPTION
                        'Invalid global capacity singleton';
                END IF;

                -- Проверяем глобальные counters.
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

                -- Проверяем counters каждого tenant.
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
                        WHERE status IN (
                            'accepted',
                            'running'
                        )
                        GROUP BY tenant_id
                    ) AS actual
                        ON actual.tenant_id = capacity.tenant_id
                    WHERE capacity.tenant_id IS NULL
                       OR capacity.pending_runs
                           <> COALESCE(actual.pending_runs, 0)
                       OR capacity.active_runs
                           <> COALESCE(actual.active_runs, 0)
                ) THEN
                    RAISE EXCEPTION
                        'Tenant capacity counters are inconsistent';
                END IF;
            END;
            $$;
            """
        )
    )


def create_topology_table() -> None:
    """Создаёт постоянную конфигурацию capacity topology."""
    op.create_table(
        TOPOLOGY_TABLE,
        sa.Column(
            "singleton_id",
            sa.Integer(),
            nullable=False,
            autoincrement=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "shard_count",
            sa.Integer(),
            nullable=False,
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
            name=op.f("pk_ai_capacity_topology"),
        ),
        sa.CheckConstraint(
            "singleton_id = 1",
            name=op.f("ck_ai_capacity_topology_singleton_valid"),
        ),
        sa.CheckConstraint(
            "shard_count BETWEEN 1 AND 32768",
            name=op.f("ck_ai_capacity_topology_shard_count_valid"),
        ),
        sa.CheckConstraint(
            """
            max_active >= shard_count
            AND max_pending_admission >= shard_count
            AND max_outstanding >= shard_count
            AND max_active <= max_outstanding
            AND max_pending_admission <= max_outstanding
            """,
            name=op.f("ck_ai_capacity_topology_limits_valid"),
        ),
    )


def create_shard_table() -> None:
    """Создаёт таблицу шардированных capacity counters."""
    op.create_table(
        SHARD_TABLE,
        sa.Column(
            "shard_id",
            sa.SmallInteger(),
            nullable=False,
            autoincrement=False,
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
            "shard_id",
            name=op.f("pk_ai_capacity_shard"),
        ),
        sa.CheckConstraint(
            "shard_id >= 0",
            name=op.f("ck_ai_capacity_shard_shard_id_valid"),
        ),
        sa.CheckConstraint(
            """
            pending_runs >= 0
            AND active_runs >= 0
            """,
            name=op.f("ck_ai_capacity_shard_counters_non_negative"),
        ),
        sa.CheckConstraint(
            """
            max_active > 0
            AND max_pending_admission > 0
            AND max_outstanding > 0
            AND max_active <= max_outstanding
            AND max_pending_admission <= max_outstanding
            """,
            name=op.f("ck_ai_capacity_shard_limits_valid"),
        ),
        sa.CheckConstraint(
            "active_runs <= max_active",
            name=op.f("ck_ai_capacity_shard_active_limit"),
        ),
        sa.CheckConstraint(
            """
            pending_runs::bigint + active_runs
                <= max_outstanding
            """,
            name=op.f("ck_ai_capacity_shard_outstanding_limit"),
        ),
    )


def initialize_topology() -> None:
    """Переносит существующие глобальные ограничения."""
    op.execute(
        sa.text(
            """
            INSERT INTO ai_capacity_topology (
                singleton_id,
                shard_count,
                max_active,
                max_pending_admission,
                max_outstanding
            )
            SELECT
                singleton_id,
                :shard_count,
                max_active,
                max_pending_admission,
                max_outstanding
            FROM ai_global_capacity
            WHERE singleton_id = 1
            """
        ).bindparams(
            shard_count=SHARD_COUNT,
        )
    )


def initialize_shards() -> None:
    """Распределяет глобальные лимиты между шардами."""
    op.execute(
        sa.text(
            """
            INSERT INTO ai_capacity_shard (
                shard_id,
                pending_runs,
                active_runs,
                max_active,
                max_pending_admission,
                max_outstanding
            )
            SELECT
                shards.shard_id,
                0,
                0,

                topology.max_active
                    / topology.shard_count
                + CASE
                    WHEN shards.shard_id <
                        topology.max_active % topology.shard_count
                    THEN 1
                    ELSE 0
                  END,

                topology.max_pending_admission
                    / topology.shard_count
                + CASE
                    WHEN shards.shard_id <
                        topology.max_pending_admission
                            % topology.shard_count
                    THEN 1
                    ELSE 0
                  END,

                topology.max_outstanding
                    / topology.shard_count
                + CASE
                    WHEN shards.shard_id <
                        topology.max_outstanding % topology.shard_count
                    THEN 1
                    ELSE 0
                  END

            FROM ai_capacity_topology AS topology

            CROSS JOIN LATERAL generate_series(
                0,
                topology.shard_count - 1
            ) AS shards(shard_id)

            WHERE topology.singleton_id = 1
            """
        )
    )


def add_tenant_shard_column() -> None:
    """Добавляет колонку для сохранения tenant shard mapping."""
    op.add_column(
        TENANT_TABLE,
        sa.Column(
            "shard_id",
            sa.SmallInteger(),
            nullable=True,
        ),
    )


def backfill_tenant_shards() -> None:
    """Назначает существующим tenants соответствующие шарды."""
    op.execute(
        sa.text(
            """
            UPDATE ai_tenant_capacity AS tenant
            SET shard_id = (
                tenant.tenant_id % topology.shard_count
            )::smallint
            FROM ai_capacity_topology AS topology
            WHERE topology.singleton_id = 1
            """
        )
    )


def validate_initial_shard_capacity() -> None:
    """Проверяет вместимость шардов перед переносом counters."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM ai_capacity_shard AS shard
                    JOIN (
                        SELECT
                            shard_id,
                            SUM(pending_runs) AS pending_runs,
                            SUM(active_runs) AS active_runs
                        FROM ai_tenant_capacity
                        GROUP BY shard_id
                    ) AS actual
                        ON actual.shard_id = shard.shard_id
                    WHERE actual.active_runs > shard.max_active
                       OR actual.pending_runs
                            + actual.active_runs
                            > shard.max_outstanding
                ) THEN
                    RAISE EXCEPTION
                        'Initial shard allocation cannot fit existing runs';
                END IF;
            END;
            $$;
            """
        )
    )


def backfill_shard_counters() -> None:
    """Переносит агрегированные tenant counters в шарды."""
    op.execute(
        sa.text(
            """
            UPDATE ai_capacity_shard AS shard
            SET
                pending_runs = actual.pending_runs,
                active_runs = actual.active_runs
            FROM (
                SELECT
                    shard_id,
                    SUM(pending_runs) AS pending_runs,
                    SUM(active_runs) AS active_runs
                FROM ai_tenant_capacity
                GROUP BY shard_id
            ) AS actual
            WHERE shard.shard_id = actual.shard_id
            """
        )
    )


def finalize_tenant_shard_mapping() -> None:
    """Устанавливает обязательность mapping и связь с shard."""
    op.alter_column(
        TENANT_TABLE,
        "shard_id",
        existing_type=sa.SmallInteger(),
        nullable=False,
    )

    op.create_foreign_key(
        op.f(SHARD_FOREIGN_KEY),
        TENANT_TABLE,
        SHARD_TABLE,
        ["shard_id"],
        ["shard_id"],
        ondelete="RESTRICT",
    )

    op.create_index(
        SHARD_INDEX,
        TENANT_TABLE,
        ["shard_id"],
        unique=False,
    )

    op.create_index(
        SHARD_SCHEDULER_INDEX,
        TENANT_TABLE,
        [
            "shard_id",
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


def validate_sharded_registry() -> None:
    """Проверяет целостность новой capacity topology."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                -- Проверяем обязательную конфигурацию.
                IF (
                    SELECT COUNT(*)
                    FROM ai_capacity_topology
                ) <> 1 THEN
                    RAISE EXCEPTION
                        'Invalid capacity topology singleton';
                END IF;

                -- Проверяем количество шардов и суммы лимитов.
                IF EXISTS (
                    SELECT 1
                    FROM ai_capacity_topology AS topology
                    CROSS JOIN (
                        SELECT
                            COUNT(*) AS shard_count,
                            SUM(max_active) AS max_active,
                            SUM(max_pending_admission)
                                AS max_pending_admission,
                            SUM(max_outstanding) AS max_outstanding
                        FROM ai_capacity_shard
                    ) AS allocated
                    WHERE topology.shard_count
                            <> allocated.shard_count
                       OR topology.max_active
                            IS DISTINCT FROM allocated.max_active
                       OR topology.max_pending_admission
                            IS DISTINCT FROM allocated.max_pending_admission
                       OR topology.max_outstanding
                            IS DISTINCT FROM allocated.max_outstanding
                ) THEN
                    RAISE EXCEPTION
                        'Shard allocations differ from global limits';
                END IF;

                -- Проверяем диапазон shard identifiers.
                IF EXISTS (
                    SELECT 1
                    FROM ai_capacity_shard AS shard
                    CROSS JOIN ai_capacity_topology AS topology
                    WHERE shard.shard_id >= topology.shard_count
                ) THEN
                    RAISE EXCEPTION
                        'Invalid capacity shard identifier';
                END IF;

                -- Проверяем tenant mapping.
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

                -- Проверяем агрегированные counters каждого шарда.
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

                -- Проверяем сохранение глобальных counters.
                IF EXISTS (
                    SELECT 1
                    FROM ai_global_capacity AS legacy
                    CROSS JOIN (
                        SELECT
                            SUM(pending_runs) AS pending_runs,
                            SUM(active_runs) AS active_runs
                        FROM ai_capacity_shard
                    ) AS actual
                    WHERE legacy.pending_runs
                            IS DISTINCT FROM actual.pending_runs
                       OR legacy.active_runs
                            IS DISTINCT FROM actual.active_runs
                ) THEN
                    RAISE EXCEPTION
                        'Shard counters differ from legacy capacity';
                END IF;

                -- Проверяем сохранение глобальных лимитов.
                IF EXISTS (
                    SELECT 1
                    FROM ai_global_capacity AS legacy
                    CROSS JOIN ai_capacity_topology AS topology
                    WHERE legacy.max_active <> topology.max_active
                       OR legacy.max_pending_admission
                            <> topology.max_pending_admission
                       OR legacy.max_outstanding
                            <> topology.max_outstanding
                ) THEN
                    RAISE EXCEPTION
                        'Topology limits differ from legacy capacity';
                END IF;
            END;
            $$;
            """
        )
    )


def validate_downgrade() -> None:
    """Запрещает откат при изменённой topology."""
    validate_legacy_registry()

    validate_sharded_registry()

    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                -- Проверяем сохранение первоначальной topology.
                IF EXISTS (
                    SELECT 1
                    FROM ai_capacity_topology
                    WHERE shard_count <> 8
                ) THEN
                    RAISE EXCEPTION
                        'Unsafe downgrade: shard topology changed';
                END IF;

                -- Не допускаем потерю перераспределённых лимитов.
                IF EXISTS (
                    SELECT 1
                    FROM ai_capacity_shard AS shard
                    CROSS JOIN ai_capacity_topology AS topology
                    WHERE
                        shard.max_active <>
                            topology.max_active / topology.shard_count
                            + CASE
                                WHEN shard.shard_id <
                                    topology.max_active
                                        % topology.shard_count
                                THEN 1
                                ELSE 0
                              END

                        OR shard.max_pending_admission <>
                            topology.max_pending_admission
                                / topology.shard_count
                            + CASE
                                WHEN shard.shard_id <
                                    topology.max_pending_admission
                                        % topology.shard_count
                                THEN 1
                                ELSE 0
                              END

                        OR shard.max_outstanding <>
                            topology.max_outstanding
                                / topology.shard_count
                            + CASE
                                WHEN shard.shard_id <
                                    topology.max_outstanding
                                        % topology.shard_count
                                THEN 1
                                ELSE 0
                              END
                ) THEN
                    RAISE EXCEPTION
                        'Unsafe downgrade: shard limits were rebalanced';
                END IF;
            END;
            $$;
            """
        )
    )


def lock_sharded_tables() -> None:
    """Блокирует старую и новую схемы перед откатом."""
    lock_legacy_tables()

    op.execute(
        sa.text(
            """
            LOCK TABLE
                ai_capacity_topology,
                ai_capacity_shard
            IN ACCESS EXCLUSIVE MODE
            """
        )
    )


def upgrade() -> None:
    """Переносит глобальную capacity в шардированную модель."""
    lock_legacy_tables()

    validate_legacy_registry()

    create_topology_table()

    create_shard_table()

    initialize_topology()

    initialize_shards()

    add_tenant_shard_column()

    backfill_tenant_shards()

    validate_initial_shard_capacity()

    backfill_shard_counters()

    finalize_tenant_shard_mapping()

    validate_sharded_registry()


def downgrade() -> None:
    """Безопасно возвращает предыдущую capacity schema."""
    lock_sharded_tables()

    validate_downgrade()

    op.drop_index(
        SHARD_SCHEDULER_INDEX,
        table_name=TENANT_TABLE,
    )

    op.drop_index(
        SHARD_INDEX,
        table_name=TENANT_TABLE,
    )

    op.drop_constraint(
        op.f(SHARD_FOREIGN_KEY),
        TENANT_TABLE,
        type_="foreignkey",
    )

    op.drop_column(
        TENANT_TABLE,
        "shard_id",
    )

    op.drop_table(
        SHARD_TABLE,
    )

    op.drop_table(
        TOPOLOGY_TABLE,
    )
