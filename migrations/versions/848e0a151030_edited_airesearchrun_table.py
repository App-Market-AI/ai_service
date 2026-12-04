"""Edited AiResearchRun table

Revision ID: 848e0a151030
Revises: d97dc1c8f76c
Create Date: 2026-12-05 00:42:40.196805

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

TABLE = "ai_research_runs"


CHECKS = {
    "identity_positive": """
        tenant_id > 0
        AND user_id > 0
    """,
    "payload_hash_length": """
        octet_length(payload_hash) = 32
    """,
    "uuid_not_nil": """
        run_id <> '00000000-0000-0000-0000-000000000000'::uuid
        AND request_id <> '00000000-0000-0000-0000-000000000000'::uuid
    """,
    "json_objects": """
        jsonb_typeof(request) = 'object'
        AND jsonb_typeof(identity_snapshot) = 'object'
        AND jsonb_typeof(effective_limits) = 'object'
    """,
    "versions_valid": """
        payload_schema_version > 0
        AND state_schema_version > 0
        AND length(btrim(graph_version)) > 0
        AND length(btrim(model_policy_version)) > 0
    """,
    "counters_valid": """
        attempt >= 0
        AND fence >= 0
        AND attempt = fence
        AND event_seq >= 0
    """,
    "lease_consistency": """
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
    "cancel_consistency": """
        cancel_requested = (cancel_requested_at IS NOT NULL)
    """,
    "terminal_timestamps": """
        (
            status IN ('succeeded', 'failed', 'cancelled')
            AND finished_at IS NOT NULL
            AND expires_at IS NOT NULL
        )
        OR
        (
            status IN ('accepted', 'running')
            AND finished_at IS NULL
            AND expires_at IS NULL
        )
    """,
    "result_consistency": """
        (
            status = 'succeeded'
            AND result_kind IS NOT NULL
            AND result_kind IN (
                'full',
                'partial',
                'no_data',
                'out_of_scope',
                'clarify'
            )
            AND error_code IS NULL
        )
        OR
        (
            status = 'failed'
            AND result_kind IS NULL
            AND error_code IS NOT NULL
            AND length(btrim(error_code)) > 0
        )
        OR
        (
            status IN ('accepted', 'running', 'cancelled')
            AND result_kind IS NULL
            AND error_code IS NULL
        )
    """,
    "timestamps_valid": """
        deadline_at > created_at
        AND available_at >= created_at
        AND (
            started_at IS NULL
            OR started_at >= created_at
        )
        AND (
            finished_at IS NULL
            OR finished_at >= created_at
        )
        AND (
            started_at IS NULL
            OR finished_at IS NULL
            OR finished_at >= started_at
        )
        AND (
            cancel_requested_at IS NULL
            OR cancel_requested_at >= created_at
        )
        AND (
            expires_at IS NULL
            OR expires_at >= finished_at
        )
    """,
    "money_non_negative": """
        budget_limit_usd >= 0
        AND budget_reserved_usd >= 0
        AND budget_spent_usd >= 0
        AND budget_unknown_usd >= 0
        AND budget_limit_usd <> 'NaN'::numeric
        AND budget_reserved_usd <> 'NaN'::numeric
        AND budget_spent_usd <> 'NaN'::numeric
        AND budget_unknown_usd <> 'NaN'::numeric
    """,
    "resources_non_negative": """
        max_total_tokens >= 0
        AND tokens_in >= 0
        AND tokens_out >= 0
        AND tokens_reserved >= 0
        AND tokens_unknown >= 0
        AND max_llm_calls >= 0
        AND llm_calls >= 0
        AND llm_calls_reserved >= 0
        AND llm_calls_unknown >= 0
        AND max_tool_calls >= 0
        AND tool_calls >= 0
        AND usage_version >= 1
    """,
    "budget_consistency": """
        budget_overrun
        OR (
            budget_spent_usd
                + budget_reserved_usd
                + budget_unknown_usd <= budget_limit_usd
            AND tokens_in::numeric
                + tokens_out
                + tokens_reserved
                + tokens_unknown <= max_total_tokens
            AND llm_calls::bigint
                + llm_calls_reserved
                + llm_calls_unknown <= max_llm_calls
            AND tool_calls <= max_tool_calls
        )
    """,
}

revision: str = "848e0a151030"
down_revision: str | Sequence[str] | None = "d97dc1c8f76c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def create_research_constraints() -> None:
    """Создаёт ограничения Research Registry."""
    for name, condition in CHECKS.items():
        op.create_check_constraint(
            op.f(f"ck_ai_research_runs_{name}"),
            TABLE,
            condition,
        )


def drop_research_constraints() -> None:
    """Удаляет ограничения Research Registry."""
    for name in reversed(tuple(CHECKS)):
        op.drop_constraint(
            op.f(f"ck_ai_research_runs_{name}"),
            TABLE,
            type_="check",
        )


def require_empty_table() -> None:
    """Проверяет возможность безопасного изменения типа tenant_id."""
    op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    op.execute(
        sa.text(
            """
            LOCK TABLE ai_research_runs
            IN ACCESS EXCLUSIVE MODE
            """
        )
    )

    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM ai_research_runs
                    LIMIT 1
                ) THEN
                    RAISE EXCEPTION
                        'Identity migration requires explicit mapping for nonempty ai_research_runs';
                END IF;
            END;
            $$;
            """
        )
    )


def upgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    require_empty_table()

    op.add_column(
        "ai_research_runs", sa.Column("user_id", sa.BigInteger(), nullable=False)
    )
    op.add_column(
        "ai_research_runs",
        sa.Column("payload_schema_version", sa.BigInteger(), nullable=False),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "effective_limits", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "cancel_requested_at", postgresql.TIMESTAMP(timezone=True), nullable=True
        ),
    )
    op.add_column(
        "ai_research_runs", sa.Column("graph_version", sa.Text(), nullable=False)
    )
    op.add_column(
        "ai_research_runs",
        sa.Column("state_schema_version", sa.BigInteger(), nullable=False),
    )
    op.add_column(
        "ai_research_runs", sa.Column("model_policy_version", sa.Text(), nullable=False)
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "budget_unknown_usd",
            sa.Numeric(precision=18, scale=9),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column("max_total_tokens", sa.BigInteger(), nullable=False),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "tokens_in", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "tokens_out", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "tokens_reserved",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "tokens_unknown",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "ai_research_runs", sa.Column("max_llm_calls", sa.Integer(), nullable=False)
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "llm_calls", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "llm_calls_reserved",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "llm_calls_unknown",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "ai_research_runs", sa.Column("max_tool_calls", sa.Integer(), nullable=False)
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "budget_overrun",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "usage_estimated",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column(
            "usage_version",
            sa.BigInteger(),
            server_default=sa.text("1"),
            nullable=False,
        ),
    )
    op.add_column(
        "ai_research_runs",
        sa.Column("expires_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
    )
    op.alter_column(
        "ai_research_runs",
        "tenant_id",
        existing_type=sa.UUID(),
        type_=sa.BigInteger(),
        existing_nullable=False,
        postgresql_using="NULL::bigint",
    )
    op.alter_column(
        "ai_research_runs",
        "budget_limit_usd",
        existing_type=sa.NUMERIC(precision=12, scale=6),
        type_=sa.Numeric(precision=18, scale=9),
        existing_nullable=False,
    )
    op.alter_column(
        "ai_research_runs",
        "budget_reserved_usd",
        existing_type=sa.NUMERIC(precision=12, scale=6),
        type_=sa.Numeric(precision=18, scale=9),
        existing_nullable=False,
        existing_server_default=sa.text("0"),
    )
    op.alter_column(
        "ai_research_runs",
        "budget_spent_usd",
        existing_type=sa.NUMERIC(precision=12, scale=6),
        type_=sa.Numeric(precision=18, scale=9),
        existing_nullable=False,
        existing_server_default=sa.text("0"),
    )
    op.drop_index(
        op.f("ai_runs_deadline_idx"),
        table_name="ai_research_runs",
        postgresql_where="(status = ANY (ARRAY['accepted'::run_status, 'running'::run_status]))",
    )
    op.create_index(
        "ai_runs_deadline_idx",
        "ai_research_runs",
        ["deadline_at", "run_id"],
        unique=False,
        postgresql_where=sa.text("status IN ('accepted', 'running')"),
    )
    op.drop_index(
        op.f("ai_runs_lease_idx"),
        table_name="ai_research_runs",
        postgresql_where="(status = 'running'::run_status)",
    )
    op.create_index(
        "ai_runs_lease_idx",
        "ai_research_runs",
        ["lease_until", "run_id"],
        unique=False,
        postgresql_where=sa.text("status = 'running'"),
    )
    op.drop_index(
        op.f("ai_runs_queue_idx"),
        table_name="ai_research_runs",
        postgresql_where="(status = 'accepted'::run_status)",
    )
    op.create_index(
        "ai_runs_queue_idx",
        "ai_research_runs",
        ["tenant_id", "available_at", "created_at", "run_id"],
        unique=False,
        postgresql_where=sa.text("status = 'accepted'"),
    )
    op.create_index(
        "ai_runs_expiration_idx",
        "ai_research_runs",
        ["expires_at", "run_id"],
        unique=False,
        postgresql_where=sa.text("status IN ('succeeded', 'failed', 'cancelled')"),
    )

    create_research_constraints()
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    require_empty_table()

    drop_research_constraints()

    op.drop_index(
        "ai_runs_expiration_idx",
        table_name="ai_research_runs",
        postgresql_where=sa.text("status IN ('succeeded', 'failed', 'cancelled')"),
    )
    op.drop_index(
        "ai_runs_queue_idx",
        table_name="ai_research_runs",
        postgresql_where=sa.text("status = 'accepted'"),
    )
    op.create_index(
        op.f("ai_runs_queue_idx"),
        "ai_research_runs",
        ["created_at"],
        unique=False,
        postgresql_where="(status = 'accepted'::run_status)",
    )
    op.drop_index(
        "ai_runs_lease_idx",
        table_name="ai_research_runs",
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index(
        op.f("ai_runs_lease_idx"),
        "ai_research_runs",
        ["lease_until"],
        unique=False,
        postgresql_where="(status = 'running'::run_status)",
    )
    op.drop_index(
        "ai_runs_deadline_idx",
        table_name="ai_research_runs",
        postgresql_where=sa.text("status IN ('accepted', 'running')"),
    )
    op.create_index(
        op.f("ai_runs_deadline_idx"),
        "ai_research_runs",
        ["deadline_at"],
        unique=False,
        postgresql_where="(status = ANY (ARRAY['accepted'::run_status, 'running'::run_status]))",
    )
    op.alter_column(
        "ai_research_runs",
        "budget_spent_usd",
        existing_type=sa.Numeric(precision=18, scale=9),
        type_=sa.NUMERIC(precision=12, scale=6),
        existing_nullable=False,
        existing_server_default=sa.text("0"),
    )
    op.alter_column(
        "ai_research_runs",
        "budget_reserved_usd",
        existing_type=sa.Numeric(precision=18, scale=9),
        type_=sa.NUMERIC(precision=12, scale=6),
        existing_nullable=False,
        existing_server_default=sa.text("0"),
    )
    op.alter_column(
        "ai_research_runs",
        "budget_limit_usd",
        existing_type=sa.Numeric(precision=18, scale=9),
        type_=sa.NUMERIC(precision=12, scale=6),
        existing_nullable=False,
    )
    op.alter_column(
        "ai_research_runs",
        "tenant_id",
        existing_type=sa.BigInteger(),
        type_=sa.UUID(),
        existing_nullable=False,
        postgresql_using="NULL::uuid",
    )
    op.drop_column("ai_research_runs", "expires_at")
    op.drop_column("ai_research_runs", "usage_version")
    op.drop_column("ai_research_runs", "usage_estimated")
    op.drop_column("ai_research_runs", "budget_overrun")
    op.drop_column("ai_research_runs", "max_tool_calls")
    op.drop_column("ai_research_runs", "llm_calls_unknown")
    op.drop_column("ai_research_runs", "llm_calls_reserved")
    op.drop_column("ai_research_runs", "llm_calls")
    op.drop_column("ai_research_runs", "max_llm_calls")
    op.drop_column("ai_research_runs", "tokens_unknown")
    op.drop_column("ai_research_runs", "tokens_reserved")
    op.drop_column("ai_research_runs", "tokens_out")
    op.drop_column("ai_research_runs", "tokens_in")
    op.drop_column("ai_research_runs", "max_total_tokens")
    op.drop_column("ai_research_runs", "budget_unknown_usd")
    op.drop_column("ai_research_runs", "model_policy_version")
    op.drop_column("ai_research_runs", "state_schema_version")
    op.drop_column("ai_research_runs", "graph_version")
    op.drop_column("ai_research_runs", "cancel_requested_at")
    op.drop_column("ai_research_runs", "effective_limits")
    op.drop_column("ai_research_runs", "payload_schema_version")
    op.drop_column("ai_research_runs", "user_id")
    # ### end Alembic commands ###
