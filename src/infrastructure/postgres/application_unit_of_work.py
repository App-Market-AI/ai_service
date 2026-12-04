from types import TracebackType
from typing import Self

from sqlalchemy.exc import DBAPIError

from src.infrastructure.postgres.error_mapping import (
    map_postgres_error,
)
from src.infrastructure.postgres.unit_of_work import (
    PostgresUnitOfWork,
    PostgresUnitOfWorkFactory,
)


class ApplicationPostgresUnitOfWork(PostgresUnitOfWork):
    """Преобразует временные ошибки БД на прикладной границе."""

    async def __aenter__(self) -> Self:
        """Открывает транзакцию с безопасным error mapping."""
        try:
            return await super().__aenter__()

        except DBAPIError as exc:
            mapped = map_postgres_error(exc)

            if mapped is not None:
                raise mapped from exc

            raise

    async def commit(self) -> None:
        """Фиксирует изменения с безопасным error mapping."""
        try:
            await super().commit()

        except DBAPIError as exc:
            mapped = map_postgres_error(exc)

            if mapped is not None:
                raise mapped from exc

            raise

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Освобождает ресурсы и преобразует ошибки транзакции."""
        try:
            await super().__aexit__(
                exc_type,
                exc_value,
                traceback,
            )

        except DBAPIError as exc:
            mapped = map_postgres_error(exc)

            if mapped is not None:
                raise mapped from exc

            raise

        if isinstance(exc_value, DBAPIError):
            mapped = map_postgres_error(exc_value)

            if mapped is not None:
                raise mapped from exc_value


class ApplicationPostgresUnitOfWorkFactory(
    PostgresUnitOfWorkFactory,
):
    """Создаёт UoW для прикладных сценариев."""

    def __call__(self) -> ApplicationPostgresUnitOfWork:
        """Возвращает новый прикладной Unit of Work."""
        return ApplicationPostgresUnitOfWork(
            session_factory=self._session_factory,
            statement_timeout_ms=(self._statement_timeout_ms),
            lock_timeout_ms=self._lock_timeout_ms,
            retention_days=self._retention_days,
        )
