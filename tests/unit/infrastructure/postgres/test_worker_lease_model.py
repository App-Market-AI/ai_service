from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
)

from src.infrastructure.postgres.models.ai_run_lease import (
    AiRunLease,
)

TABLE = AiRunLease.__table__


def test_worker_lease_table_name():
    """Проверяет название Lease-таблицы."""
    assert TABLE.name == "ai_run_leases"


def test_worker_lease_primary_key():
    """Проверяет уникальность Lease на ResearchRun."""
    assert tuple(TABLE.primary_key.columns.keys()) == ("run_id",)


def test_worker_lease_foreign_key():
    """Проверяет связь Lease с ResearchRun."""
    foreign_key = next(iter(TABLE.c.run_id.foreign_keys))

    assert foreign_key.target_fullname == "ai_research_runs.run_id"

    assert foreign_key.ondelete == "CASCADE"


def test_worker_lease_fence_type():
    """Проверяет тип fencing token."""
    assert isinstance(
        TABLE.c.fence.type,
        BigInteger,
    )

    assert not TABLE.c.fence.nullable


def test_worker_lease_timestamps():
    """Проверяет timezone-aware timestamps."""
    for column_name in (
        "lease_until",
        "heartbeat_at",
    ):
        column = TABLE.c[column_name]

        assert isinstance(
            column.type,
            DateTime,
        )

        assert column.type.timezone

        assert not column.nullable


def test_worker_lease_fillfactor():
    """Проверяет настройку PostgreSQL fillfactor."""
    assert TABLE.dialect_options["postgresql"]["with"]["fillfactor"] == "70"


def test_worker_lease_expiration_index():
    """Проверяет структуру индекса истечения Lease."""
    indexes = {index.name: index for index in TABLE.indexes}

    index = indexes["ai_run_leases_expiration_idx"]

    assert tuple(index.columns.keys()) == (
        "lease_until",
        "run_id",
    )


def test_worker_lease_check_constraints():
    """Проверяет ограничения Lease-таблицы."""
    names = {
        constraint.name
        for constraint in TABLE.constraints
        if isinstance(
            constraint,
            CheckConstraint,
        )
    }

    assert names == {
        "ck_ai_run_leases_fence_positive",
        "ck_ai_run_leases_worker_id_valid",
        "ck_ai_run_leases_heartbeat_before_expiration",
    }
