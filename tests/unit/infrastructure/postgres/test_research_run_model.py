import pytest
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Numeric,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID

from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
)

TABLE = AiResearchRun.__table__


def test_research_runs_table_name():
    """Проверяет название таблицы."""
    assert TABLE.name == "ai_research_runs"


def test_run_primary_key():
    """Проверяет UUID primary key."""
    assert list(TABLE.primary_key.columns.keys()) == [
        "run_id",
    ]

    assert isinstance(
        TABLE.c.run_id.type,
        UUID,
    )


@pytest.mark.parametrize(
    "column_name",
    ["tenant_id", "user_id"],
)
def test_bigint_identity(column_name):
    """Проверяет BIGINT identity."""
    column = TABLE.c[column_name]

    assert isinstance(column.type, BigInteger)
    assert not column.nullable


def test_idempotency_unique_constraint():
    """Проверяет уникальность ключа идемпотентности."""
    assert any(
        isinstance(constraint, UniqueConstraint)
        and tuple(constraint.columns.keys())
        == (
            "tenant_id",
            "request_id",
        )
        for constraint in TABLE.constraints
    )


@pytest.mark.parametrize(
    "column_name",
    [
        "budget_limit_usd",
        "budget_reserved_usd",
        "budget_spent_usd",
        "budget_unknown_usd",
    ],
)
def test_money_precision(column_name):
    """Проверяет точность денежных значений."""
    column_type = TABLE.c[column_name].type

    assert isinstance(column_type, Numeric)
    assert column_type.precision == 18
    assert column_type.scale == 9


@pytest.mark.parametrize(
    "column_name",
    [
        "created_at",
        "available_at",
        "deadline_at",
        "started_at",
        "finished_at",
        "cancel_requested_at",
        "expires_at",
    ],
)
def test_timezone_aware_timestamp_columns(column_name):
    """Проверяет наличие timezone."""
    column_type = TABLE.c[column_name].type

    assert isinstance(column_type, TIMESTAMP)
    assert column_type.timezone is True


@pytest.mark.parametrize(
    "column_name",
    [
        "user_id",
        "effective_limits",
        "payload_schema_version",
        "graph_version",
        "state_schema_version",
        "model_policy_version",
        "max_total_tokens",
        "max_tool_calls",
        "max_llm_calls",
    ],
)
def test_required_columns(column_name):
    """Проверяет обязательность колонок."""
    assert not TABLE.c[column_name].nullable


@pytest.mark.parametrize(
    ("index_name", "column_names"),
    [
        (
            "ai_runs_queue_idx",
            (
                "tenant_id",
                "available_at",
                "created_at",
                "run_id",
            ),
        ),
        (
            "ai_runs_deadline_idx",
            (
                "deadline_at",
                "run_id",
            ),
        ),
        (
            "ai_runs_expiration_idx",
            (
                "expires_at",
                "run_id",
            ),
        ),
    ],
)
def test_partial_indexes(index_name, column_names):
    """Проверяет структуру partial indexes."""
    indexes = {index.name: index for index in TABLE.indexes}

    index = indexes[index_name]

    assert tuple(index.columns.keys()) == column_names

    assert index.dialect_options["postgresql"]["where"] is not None


@pytest.mark.parametrize(
    "constraint_name",
    [
        "identity_positive",
        "payload_hash_length",
        "uuid_not_nil",
        "json_objects",
        "versions_valid",
        "counters_valid",
        "running_state_valid",
        "cancel_consistency",
        "terminal_timestamps",
        "result_consistency",
        "timestamps_valid",
        "money_non_negative",
        "resources_non_negative",
        "budget_consistency",
    ],
)
def test_required_check_constraints(constraint_name):
    """Проверяет регистрацию CHECK constraints в ORM."""
    names = {
        constraint.name
        for constraint in TABLE.constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert f"ck_ai_research_runs_{constraint_name}" in names


def test_postgres_enum_values():
    """Проверяет сохранение значений RunStatus."""
    assert TABLE.c.status.type.enums == [
        "accepted",
        "running",
        "succeeded",
        "failed",
        "cancelled",
    ]


def test_legacy_lease_columns_removed():
    """Проверяет отсутствие устаревших Lease-колонок."""
    assert "worker_id" not in TABLE.c
    assert "lease_until" not in TABLE.c


def test_legacy_lease_index_removed():
    """Проверяет отсутствие устаревшего Lease-индекса."""
    indexes = {index.name for index in TABLE.indexes}

    assert "ai_runs_lease_idx" not in indexes
