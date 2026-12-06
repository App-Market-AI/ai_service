from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)

from src.domain.security.context import SecurityContext
from src.infrastructure.postgres.application_unit_of_work import (
    ApplicationPostgresUnitOfWork,
)
from src.infrastructure.postgres.security_context import (
    DatabaseSecurityContext,
    PostgresSecurityContextBinder,
)


class SecureApplicationPostgresUnitOfWork(
    ApplicationPostgresUnitOfWork,
):
    """Управляет защищённой пользовательской транзакцией."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        security_context: SecurityContext,
        statement_timeout_ms: int = 2000,
        lock_timeout_ms: int = 500,
        retention_days: int = 30,
    ) -> None:
        super().__init__(
            session_factory=session_factory,
            statement_timeout_ms=statement_timeout_ms,
            lock_timeout_ms=lock_timeout_ms,
            retention_days=retention_days,
        )

        self._database_security_context = DatabaseSecurityContext.from_security_context(
            security_context,
        )

    async def _initialize_transaction(
        self,
        session: AsyncSession,
    ) -> None:
        """Устанавливает доверенный контекст текущей транзакции."""
        await super()._initialize_transaction(session)

        await PostgresSecurityContextBinder.bind(
            session,
            self._database_security_context,
        )


class SecureApplicationPostgresUnitOfWorkFactory:
    """Создаёт независимые защищённые Unit of Work."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        statement_timeout_ms: int = 2000,
        lock_timeout_ms: int = 500,
        retention_days: int = 30,
    ) -> None:
        self._session_factory = session_factory

        self._statement_timeout_ms = statement_timeout_ms

        self._lock_timeout_ms = lock_timeout_ms

        self._retention_days = retention_days

    def __call__(
        self,
        *,
        security_context: SecurityContext,
    ) -> SecureApplicationPostgresUnitOfWork:
        """Создаёт новую защищённую транзакционную границу."""
        return SecureApplicationPostgresUnitOfWork(
            session_factory=self._session_factory,
            security_context=security_context,
            statement_timeout_ms=self._statement_timeout_ms,
            lock_timeout_ms=self._lock_timeout_ms,
            retention_days=self._retention_days,
        )
