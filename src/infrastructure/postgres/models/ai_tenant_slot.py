import uuid

from sqlalchemy import (
    CheckConstraint,
    Integer,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base


class AiTenantSlot(Base):
    """Счётчик активных run на tenant и его лимит."""

    __tablename__ = "ai_tenant_slots"
    __table_args__ = (
        CheckConstraint("active_runs >= 0", name="active_runs_non_negative"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    active_runs: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    max_runs: Mapped[int] = mapped_column(Integer, server_default=text("5"))
