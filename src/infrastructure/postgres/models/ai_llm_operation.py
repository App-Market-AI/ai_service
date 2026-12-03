import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    ForeignKey,
    Integer,
    Numeric,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base

TZ = TIMESTAMP(timezone=True)


class AiLlmOperation(Base):
    """[П] Журнал LLM-вызовов: резерв, результат, статус."""

    __tablename__ = "ai_llm_operations"

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_research_runs.run_id", ondelete="CASCADE"),
        primary_key=True,
    )

    operation_id: Mapped[str] = mapped_column(Text, primary_key=True)

    role: Mapped[str] = mapped_column(Text)

    model: Mapped[str] = mapped_column(Text)

    prompt_version: Mapped[str] = mapped_column(Text)

    status: Mapped[str] = mapped_column(Text)

    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))

    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))

    tokens_in: Mapped[int | None] = mapped_column(Integer)

    tokens_out: Mapped[int | None] = mapped_column(Integer)

    response: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    created_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())

    updated_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())
