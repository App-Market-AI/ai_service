"""Fix global capacity constraints.

Revision ID: f83c21a9d406
Revises: ac7354da548c
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f83c21a9d406"

down_revision: str | Sequence[str] | None = "ac7354da548c"

branch_labels: str | Sequence[str] | None = None

depends_on: str | Sequence[str] | None = None


TABLE = "ai_global_capacity"


CHECKS = {
    "counters_non_negative": """
        pending_runs >= 0
        AND active_runs >= 0
    """,
    "limits_valid": """
        max_active > 0
        AND max_pending_admission > 0
        AND max_outstanding > 0
        AND max_active <= max_outstanding
        AND max_pending_admission <= max_outstanding
    """,
    "active_limit": """
        active_runs <= max_active
    """,
    "outstanding_limit": """
        pending_runs::bigint + active_runs <= max_outstanding
    """,
}


def upgrade() -> None:
    """Добавляет недостающие ограничения глобальной ёмкости."""
    op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    for name, condition in CHECKS.items():
        op.create_check_constraint(
            op.f(f"ck_ai_global_capacity_{name}"),
            TABLE,
            condition,
        )


def downgrade() -> None:
    """Удаляет добавленные ограничения глобальной ёмкости."""
    op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    for name in reversed(tuple(CHECKS)):
        op.drop_constraint(
            op.f(f"ck_ai_global_capacity_{name}"),
            TABLE,
            type_="check",
        )
