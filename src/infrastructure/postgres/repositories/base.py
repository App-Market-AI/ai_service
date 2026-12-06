from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.research.persistence_errors import (
    ResearchLockRequiredError,
    ResearchTransactionRequiredError,
)

LOCKED_RUNS_KEY = "research_locked_runs"


class BaseRepository:
    """Базовый Repository внутри внешней транзакции."""

    def __init__(
        self,
        session: AsyncSession,
    ) -> None:
        self._session = session

    def _require_transaction(self) -> None:
        """Проверяет наличие активной транзакции."""
        if not self._session.in_transaction():
            raise ResearchTransactionRequiredError(
                "Repository operation requires active transaction"
            )

        if not self._session.is_active:
            raise ResearchTransactionRequiredError("Repository transaction is inactive")

    def _register_locked_run(
        self,
        run_id: UUID,
    ) -> None:
        """Регистрирует Run, заблокированный текущей транзакцией."""
        self._require_transaction()

        locked_runs = self._session.info.setdefault(
            LOCKED_RUNS_KEY,
            set(),
        )

        locked_runs.add(run_id)

    def _require_locked_run(
        self,
        run_id: UUID,
    ) -> None:
        """Запрещает дочернюю запись без блокировки Run."""
        self._require_transaction()

        locked_runs = self._session.info.get(
            LOCKED_RUNS_KEY,
            set(),
        )

        if run_id not in locked_runs:
            raise ResearchLockRequiredError("Research write requires locked parent run")

    def _unregister_locked_run(
        self,
        run_id: UUID,
    ) -> None:
        """Удаляет разрешение на дочерние операции с Run."""
        locked_runs = self._session.info.get(
            LOCKED_RUNS_KEY,
        )

        if locked_runs is not None:
            locked_runs.discard(run_id)
