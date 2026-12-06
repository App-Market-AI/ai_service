from datetime import timedelta
from hmac import compare_digest
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from src.domain.research.claim_errors import (
    ClaimConsistencyError,
    ClaimIdempotencyConflictError,
    ClaimReceiptExpiredError,
)
from src.infrastructure.postgres.models.ai_execution_command import (
    AiExecutionCommand,
)
from src.infrastructure.postgres.repositories.base import (
    BaseRepository,
)


class ExecutionCommandRepository(BaseRepository):
    """Управляет durable receipts в рамках текущей транзакции."""

    async def acquire(
        self,
        *,
        command_type: str,
        caller_id: str,
        command_id: UUID,
        request_hash: bytes,
        retention_seconds: int = 86_400,
    ) -> AiExecutionCommand:
        """Создаёт или блокирует существующую команду."""
        self._require_transaction()

        if len(request_hash) != 32:
            raise ValueError("Invalid request hash")

        if retention_seconds <= 0:
            raise ValueError("Invalid command retention")

        statement = (
            insert(AiExecutionCommand)
            .values(
                command_type=command_type,
                caller_id=caller_id,
                command_id=command_id,
                request_hash=request_hash,
                created_at=func.clock_timestamp(),
                expires_at=(
                    func.clock_timestamp() + timedelta(seconds=retention_seconds)
                ),
            )
            .on_conflict_do_nothing(
                index_elements=[
                    AiExecutionCommand.command_type,
                    AiExecutionCommand.caller_id,
                    AiExecutionCommand.command_id,
                ],
            )
        )

        await self._session.execute(statement)

        result = await self._session.execute(
            select(AiExecutionCommand)
            .where(
                AiExecutionCommand.command_type == command_type,
                AiExecutionCommand.caller_id == caller_id,
                AiExecutionCommand.command_id == command_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        command = result.scalar_one_or_none()

        if command is None:
            raise ClaimConsistencyError("Execution command is unavailable")

        if not compare_digest(
            command.request_hash,
            request_hash,
        ):
            raise ClaimIdempotencyConflictError("Execution command payload conflict")

        now = await self._session.scalar(select(func.clock_timestamp()))

        if now is None:
            raise ClaimConsistencyError("Database clock is unavailable")

        if command.expires_at <= now:
            raise ClaimReceiptExpiredError("Execution command expired")

        return command

    async def complete(
        self,
        *,
        command: AiExecutionCommand,
        response: dict[str, Any],
    ) -> None:
        """Сохраняет результат ранее заблокированной команды."""
        self._require_transaction()

        if command.completed_at is not None:
            raise ClaimConsistencyError("Execution command already completed")

        now = await self._session.scalar(select(func.clock_timestamp()))

        if now is None:
            raise ClaimConsistencyError("Database clock is unavailable")

        if now >= command.expires_at:
            raise ClaimReceiptExpiredError("Execution command expired")

        command.response = response
        command.completed_at = now

        await self._session.flush()
