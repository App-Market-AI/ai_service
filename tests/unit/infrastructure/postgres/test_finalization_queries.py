import pytest
from sqlalchemy.dialects import postgresql

from src.infrastructure.postgres.repositories.finalization_queries import (
    CREATE_FINALIZATION_EVENT,
    CREATE_FINALIZATION_RESULT,
    DELETE_FINALIZATION_LEASE,
    FINALIZE_RUNNING_RESEARCH,
    GET_FINALIZATION_DATABASE_TIME,
    LOCK_FINALIZATION_LEASE,
    LOCK_FINALIZATION_RUN,
    LOCK_FINALIZATION_SHARD,
    LOCK_FINALIZATION_TENANT,
    RELEASE_FINALIZATION_SHARD_CAPACITY,
    RELEASE_FINALIZATION_TENANT_CAPACITY,
    RESOLVE_FINALIZATION_SHARD,
)


def compile_query(statement) -> str:
    """Компилирует запрос для PostgreSQL."""
    compiled = statement.compile(
        dialect=postgresql.dialect(),
    )

    return " ".join(
        str(compiled).lower().split(),
    )


@pytest.mark.parametrize(
    ("statement", "table_name"),
    [
        (
            LOCK_FINALIZATION_SHARD,
            "ai_capacity_shard",
        ),
        (
            LOCK_FINALIZATION_TENANT,
            "ai_tenant_capacity",
        ),
        (
            LOCK_FINALIZATION_RUN,
            "ai_research_runs",
        ),
        (
            LOCK_FINALIZATION_LEASE,
            "ai_run_leases",
        ),
    ],
)
def test_finalization_queries_lock_expected_table(
    statement,
    table_name,
):
    """Проверяет блокировку необходимых записей."""
    sql = compile_query(statement)

    assert f"for update of {table_name}" in sql

    assert "skip locked" not in sql


def test_resolve_shard_does_not_lock_tenant():
    """Определяет shard без нарушения порядка блокировок."""
    sql = compile_query(
        RESOLVE_FINALIZATION_SHARD,
    )

    assert "ai_tenant_capacity" in sql

    assert "for update" not in sql


def test_run_lock_requires_tenant_identity():
    """Ограничивает поиск исследования конкретным tenant."""
    compiled = LOCK_FINALIZATION_RUN.compile(
        dialect=postgresql.dialect(),
    )

    assert "target_run_id" in compiled.params

    assert "target_tenant_id" in compiled.params


def test_finalization_uses_actual_database_time():
    """Использует актуальные часы PostgreSQL."""
    sql = compile_query(
        GET_FINALIZATION_DATABASE_TIME,
    )

    assert "clock_timestamp()" in sql


def test_finalization_update_requires_current_ownership():
    """Требует актуального Worker и Fencing Token."""
    compiled = FINALIZE_RUNNING_RESEARCH.compile(
        dialect=postgresql.dialect(),
    )

    sql = compile_query(
        FINALIZE_RUNNING_RESEARCH,
    )

    assert "target_run_id" in compiled.params

    assert "target_tenant_id" in compiled.params

    assert "target_worker_id" in compiled.params

    assert "expected_fence" in compiled.params

    assert "exists" in sql

    assert "ai_run_leases" in sql

    assert "clock_timestamp()" in sql

    assert "returning" in sql


def test_finalization_checks_resource_reservations():
    """Не допускает финализацию с активными резервированиями."""
    sql = compile_query(
        FINALIZE_RUNNING_RESEARCH,
    )

    assert "budget_reserved_usd" in sql

    assert "tokens_reserved" in sql

    assert "llm_calls_reserved" in sql


def test_finalization_checks_cancellation():
    """Проверяет отсутствие запроса отмены."""
    sql = compile_query(
        FINALIZE_RUNNING_RESEARCH,
    )

    assert "cancel_requested is false" in sql


def test_finalization_result_is_insert_only():
    """Создаёт результат без перезаписи существующей записи."""
    sql = compile_query(
        CREATE_FINALIZATION_RESULT,
    )

    assert "insert into ai_run_results" in sql

    assert "result_schema_version" in sql

    assert "usage_version" in sql

    assert "on conflict" not in sql


@pytest.mark.parametrize(
    ("statement", "table_name"),
    [
        (
            RELEASE_FINALIZATION_TENANT_CAPACITY,
            "ai_tenant_capacity",
        ),
        (
            RELEASE_FINALIZATION_SHARD_CAPACITY,
            "ai_capacity_shard",
        ),
    ],
)
def test_finalization_releases_active_capacity(
    statement,
    table_name,
):
    """Уменьшает только счётчик активных исследований."""
    sql = compile_query(statement)

    assert f"update {table_name}" in sql

    assert "active_runs" in sql

    assert "returning" in sql

    assert "pending_runs" not in sql


def test_finalization_deletes_exact_lease_generation():
    """Удаляет владение конкретного поколения Worker."""
    compiled = DELETE_FINALIZATION_LEASE.compile(
        dialect=postgresql.dialect(),
    )

    sql = compile_query(
        DELETE_FINALIZATION_LEASE,
    )

    assert "delete from ai_run_leases" in sql

    assert "target_run_id" in compiled.params

    assert "target_worker_id" in compiled.params

    assert "expected_fence" in compiled.params

    assert "returning" in sql


def test_finalization_creates_terminal_event():
    """Создаёт терминальное событие исследования."""
    compiled = CREATE_FINALIZATION_EVENT.compile(
        dialect=postgresql.dialect(),
    )

    sql = compile_query(
        CREATE_FINALIZATION_EVENT,
    )

    assert "insert into ai_run_events" in sql

    assert "target_event_seq" in compiled.params

    assert "event_payload" in compiled.params

    assert compiled.params["type"] == "run_finished"
