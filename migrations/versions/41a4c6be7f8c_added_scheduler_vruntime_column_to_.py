"""Added scheduler_vruntime column to AiCapacityShard table

Revision ID: 41a4c6be7f8c
Revises: 04e38529af5c
Create Date: 2026-12-06 13:53:25.558001

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "41a4c6be7f8c"
down_revision: str | Sequence[str] | None = "04e38529af5c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Добавляет persistent watermark планировщика."""
    op.add_column(
        "ai_capacity_shard",
        sa.Column(
            "scheduler_vruntime",
            sa.Numeric(
                precision=28,
                scale=12,
            ),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )

    op.create_check_constraint(
        op.f("ck_ai_capacity_shard_scheduler_vruntime_valid"),
        "ai_capacity_shard",
        """
        scheduler_vruntime >= 0
        AND scheduler_vruntime <> 'NaN'::numeric
        """,
    )


def downgrade() -> None:
    """Удаляет persistent watermark планировщика."""
    op.drop_constraint(
        op.f("ck_ai_capacity_shard_scheduler_vruntime_valid"),
        "ai_capacity_shard",
        type_="check",
    )

    op.drop_column(
        "ai_capacity_shard",
        "scheduler_vruntime",
    )
