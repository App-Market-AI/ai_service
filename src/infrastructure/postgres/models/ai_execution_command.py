from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Index,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import (
    BYTEA,
    JSONB,
    TIMESTAMP,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base


class AiExecutionCommand(Base):
    """Хранит результат идемпотентной команды Execution Plane."""

    __tablename__ = "ai_execution_commands"

    __table_args__ = (
        CheckConstraint(
            "octet_length(request_hash) = 32",
            name="request_hash_valid",
        ),
        CheckConstraint(
            """
            (response IS NULL)
                = (completed_at IS NULL)
            """,
            name="completion_consistency",
        ),
        CheckConstraint(
            """
            response IS NULL
            OR jsonb_typeof(response) = 'object'
            """,
            name="response_valid",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="expiration_valid",
        ),
        CheckConstraint(
            """
            completed_at IS NULL
            OR completed_at >= created_at
            """,
            name="completion_timestamp_valid",
        ),
        CheckConstraint(
            "char_length(caller_id) BETWEEN 1 AND 128",
            name="caller_valid",
        ),
        Index(
            "ai_execution_commands_expiration_idx",
            "expires_at",
        ),
    )

    command_type: Mapped[str] = mapped_column(
        Text,
        primary_key=True,
    )

    caller_id: Mapped[str] = mapped_column(
        Text,
        primary_key=True,
    )

    command_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
    )

    request_hash: Mapped[bytes] = mapped_column(
        BYTEA,
        nullable=False,
    )

    response: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True),
        nullable=True,
    )

    expires_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True),
        nullable=False,
    )
