"""Added admission_enabled to AiTenantCapacity table.

Revision ID: 6c3521ce2a0d
Revises: e32337ae0c0b
Create Date: 2026-12-05 03:55:11.155754
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6c3521ce2a0d"
down_revision: str | Sequence[str] | None = "e32337ae0c0b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TABLE = "ai_tenant_capacity"


def lock_table() -> None:
    """Блокирует таблицу на время изменения схемы."""
    op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))

    op.execute(
        sa.text(
            """
            LOCK TABLE ai_tenant_capacity
            IN ACCESS EXCLUSIVE MODE
            """
        )
    )


def validate_downgrade() -> None:
    """Запрещает откат при наличии заблокированных tenants."""
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM ai_tenant_capacity
                    WHERE admission_enabled = FALSE
                    LIMIT 1
                ) THEN
                    RAISE EXCEPTION
                        'Unsafe admission downgrade: disabled tenants exist';
                END IF;
            END;
            $$;
            """
        )
    )


def upgrade() -> None:
    """Добавляет управление доступностью tenant admission."""
    lock_table()

    op.add_column(
        TABLE,
        sa.Column(
            "admission_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Удаляет настройку admission после проверки безопасности."""
    lock_table()

    # Проверяем отсутствие заблокированных tenants.
    validate_downgrade()

    # Удаляем колонку только после успешной проверки.
    op.drop_column(
        TABLE,
        "admission_enabled",
    )
