import pytest
from sqlalchemy.dialects import postgresql

from src.infrastructure.postgres.repositories.claim_queries import (
    CLAIM_LOCKED_RUN_SQL,
    CREATE_CLAIM_EVENT_SQL,
    CREATE_CLAIM_LEASE_SQL,
    GET_CLAIM_ASSIGNMENTS_BATCH_SQL,
    GET_COMPETING_VRUNTIME_SQL,
    GET_EXECUTION_CONTEXTS_SQL,
    GET_LOCKED_SHARD_SQL,
    LOCK_CLAIM_RUN_SQL,
    LOCK_CLAIM_SHARD_SQL,
    LOCK_CLAIM_TENANTS_SQL,
    UPDATE_CLAIM_SHARD_SQL,
    UPDATE_CLAIM_TENANT_SQL,
)
from src.infrastructure.postgres.repositories.scheduler_repository import (
    FIND_CANDIDATE_SQL,
)

STATEMENTS = (
    LOCK_CLAIM_SHARD_SQL,
    LOCK_CLAIM_TENANTS_SQL,
    LOCK_CLAIM_RUN_SQL,
    CLAIM_LOCKED_RUN_SQL,
    CREATE_CLAIM_LEASE_SQL,
    UPDATE_CLAIM_TENANT_SQL,
    UPDATE_CLAIM_SHARD_SQL,
    CREATE_CLAIM_EVENT_SQL,
    GET_LOCKED_SHARD_SQL,
    GET_COMPETING_VRUNTIME_SQL,
    GET_CLAIM_ASSIGNMENTS_BATCH_SQL,
    GET_EXECUTION_CONTEXTS_SQL,
    FIND_CANDIDATE_SQL,
)


@pytest.mark.parametrize(
    "statement",
    STATEMENTS,
)
def test_postgres_query_compilation(
    statement,
):
    """Проверяет возможность компиляции PostgreSQL-запроса."""
    compiled = statement.compile(
        dialect=postgresql.dialect(),
    )

    assert str(compiled)


@pytest.mark.parametrize(
    "statement",
    [
        LOCK_CLAIM_SHARD_SQL,
        LOCK_CLAIM_TENANTS_SQL,
        LOCK_CLAIM_RUN_SQL,
    ],
)
def test_claim_queries_preserve_skip_locked(
    statement,
):
    """Проверяет сохранение конкурентных блокировок."""
    compiled = str(
        statement.compile(
            dialect=postgresql.dialect(),
        )
    ).upper()

    assert "FOR UPDATE" in compiled
    assert "SKIP LOCKED" in compiled


@pytest.mark.parametrize(
    "statement",
    [
        CLAIM_LOCKED_RUN_SQL,
        CREATE_CLAIM_LEASE_SQL,
        UPDATE_CLAIM_SHARD_SQL,
        UPDATE_CLAIM_TENANT_SQL,
    ],
)
def test_claim_queries_preserve_returning(
    statement,
):
    """Проверяет атомарное получение результата мутации."""
    compiled = str(
        statement.compile(
            dialect=postgresql.dialect(),
        )
    ).upper()

    assert "RETURNING" in compiled


def test_scheduler_preserves_lateral_join():
    """Проверяет сохранение LATERAL и MATERIALIZED CTE."""
    compiled = str(
        FIND_CANDIDATE_SQL.compile(
            dialect=postgresql.dialect(),
        )
    ).upper()

    assert "LATERAL" in compiled
    assert "MATERIALIZED" in compiled
    assert "EXISTS" in compiled
