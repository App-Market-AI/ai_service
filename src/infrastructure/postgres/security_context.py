from dataclasses import dataclass
from typing import Final, Self

from sqlalchemy import (
    String,
    cast,
    func,
    literal_column,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.research.identity import ResearchIdentity
from src.domain.security.context import SecurityContext
from src.domain.security.errors import (
    InvalidSecurityContextError,
)
from src.domain.security.policy import SecurityPolicy

API_DATABASE_ROLE: Final[str] = "ai_api"

BOUND_SECURITY_TRANSACTION_KEY: Final[str] = "bound_security_transaction"


class DatabaseSecurityContextError(RuntimeError):
    """Ошибка установки контекста безопасности PostgreSQL."""


@dataclass(frozen=True, slots=True)
class DatabaseSecurityContext:
    """Содержит подтверждённую identity для транзакции Public API."""

    identity: ResearchIdentity

    def __post_init__(self) -> None:
        """Проверяет корректность identity."""
        if not isinstance(self.identity, ResearchIdentity):
            raise InvalidSecurityContextError("Invalid database security identity")

    @property
    def tenant_id(self) -> int:
        """Возвращает идентификатор tenant."""
        return self.identity.tenant_id

    @property
    def user_id(self) -> int:
        """Возвращает идентификатор пользователя."""
        return self.identity.user_id

    @classmethod
    def from_security_context(
        cls,
        context: SecurityContext | None,
    ) -> Self:
        """Создаёт контекст БД из доверенного контекста Backend."""
        identity = SecurityPolicy.require_research_identity(
            context,
        )

        return cls(identity=identity)


class PostgresSecurityContextBinder:
    """Устанавливает контекст безопасности текущей транзакции."""

    @staticmethod
    async def bind(
        session: AsyncSession,
        context: DatabaseSecurityContext,
    ) -> None:
        """Однократно устанавливает контекст корневой транзакции."""
        if not isinstance(context, DatabaseSecurityContext):
            raise DatabaseSecurityContextError("Database security context is required")

        if not session.in_transaction():
            raise DatabaseSecurityContextError("Active transaction is required")

        if session.in_nested_transaction():
            raise DatabaseSecurityContextError(
                "Security context requires root transaction"
            )

        if not session.is_active:
            raise DatabaseSecurityContextError("Database transaction is inactive")

        transaction = session.sync_session.get_transaction()

        if transaction is None:
            raise DatabaseSecurityContextError("Active root transaction is required")

        bound_transaction = session.info.get(
            BOUND_SECURITY_TRANSACTION_KEY,
        )

        if bound_transaction is transaction:
            raise DatabaseSecurityContextError(
                "Database security context is already bound"
            )

        # Регистрируем попытку установки до первого SQL-запроса.
        # При ошибке транзакция должна быть завершена.
        session.info[BOUND_SECURITY_TRANSACTION_KEY] = transaction

        await PostgresSecurityContextBinder._ensure_runtime_role(
            session,
        )

        await session.execute(
            select(
                func.set_config(
                    "app.tenant_id",
                    str(context.tenant_id),
                    True,
                ),
                func.set_config(
                    "app.user_id",
                    str(context.user_id),
                    True,
                ),
            )
        )

    @staticmethod
    async def _ensure_runtime_role(
        session: AsyncSession,
    ) -> None:
        """Проверяет использование ожидаемой PostgreSQL-роли."""
        result = await session.execute(
            select(
                cast(
                    literal_column("session_user"),
                    String,
                ).label("session_role"),
                cast(
                    literal_column("current_user"),
                    String,
                ).label("current_role"),
                func.current_setting(
                    "row_security",
                ).label("row_security"),
            )
        )

        row = result.one()

        if (
            row.session_role != API_DATABASE_ROLE
            or row.current_role != API_DATABASE_ROLE
        ):
            raise DatabaseSecurityContextError("Unexpected database runtime role")

        if row.row_security != "on":
            raise DatabaseSecurityContextError("Database row security is disabled")
