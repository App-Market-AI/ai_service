from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql import Select

from src.domain.research.identity import ResearchIdentity
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import (
    InvalidSecurityContextError,
    SecurityPermissionDeniedError,
    UnauthenticatedError,
)
from src.domain.security.identity import ServiceIdentity
from src.infrastructure.postgres.security_context import (
    DatabaseSecurityContext,
    DatabaseSecurityContextError,
    PostgresSecurityContextBinder,
)


def assert_security_context_statement(
    statement: Select,
    *,
    tenant_id: int,
    user_id: int,
) -> None:
    """Проверяет параметры установки PostgreSQL Security Context."""
    expressions = list(statement.selected_columns)

    assert len(expressions) == 2

    tenant_statement = expressions[0].compile(
        dialect=postgresql.dialect(),
    )

    user_statement = expressions[1].compile(
        dialect=postgresql.dialect(),
    )

    assert "set_config(" in str(tenant_statement)
    assert "set_config(" in str(user_statement)

    assert tuple(tenant_statement.params.values()) == (
        "app.tenant_id",
        str(tenant_id),
        True,
    )

    assert tuple(user_statement.params.values()) == (
        "app.user_id",
        str(user_id),
        True,
    )


@pytest.fixture
def backend_context():
    """Создаёт подтверждённый контекст Backend."""
    return SecurityContext.for_backend(
        service=ServiceIdentity(
            service_kind=ServiceKind.BACKEND,
            subject="backend-service",
        ),
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
    )


@pytest.fixture
def worker_context():
    """Создаёт контекст исполнительного Worker."""
    return SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject="worker-01",
        ),
        worker_id="worker-01",
    )


@pytest.fixture
def database_context(backend_context):
    """Создаёт контекст безопасности PostgreSQL."""
    return DatabaseSecurityContext.from_security_context(
        backend_context,
    )


@pytest.fixture
def session():
    """Создаёт тестовую SQLAlchemy Session."""
    session = MagicMock()

    session.info = {}

    session.in_transaction.return_value = True

    session.in_nested_transaction.return_value = False

    session.is_active = True

    session.sync_session.get_transaction.return_value = object()

    result = MagicMock()

    result.one.return_value = MagicMock(
        session_role="ai_api",
        current_role="ai_api",
        row_security="on",
    )

    session.execute = AsyncMock(
        return_value=result,
    )

    return session


def test_database_context_from_backend(backend_context):
    """Создаёт PostgreSQL Context из Backend SecurityContext."""
    context = DatabaseSecurityContext.from_security_context(
        backend_context,
    )

    assert context.identity == backend_context.research_identity

    assert context.tenant_id == 125

    assert context.user_id == 408


def test_database_context_requires_authentication():
    """Запрещает создание контекста без аутентификации."""
    with pytest.raises(UnauthenticatedError):
        DatabaseSecurityContext.from_security_context(
            None,
        )


def test_worker_cannot_create_api_database_context(
    worker_context,
):
    """Запрещает Worker создавать пользовательский контекст."""
    with pytest.raises(SecurityPermissionDeniedError):
        DatabaseSecurityContext.from_security_context(
            worker_context,
        )


@pytest.mark.parametrize(
    "identity",
    [
        None,
        "invalid",
        125,
        {"tenant_id": 125, "user_id": 408},
    ],
)
def test_invalid_database_identity(identity):
    """Отклоняет некорректную identity контекста БД."""
    with pytest.raises(InvalidSecurityContextError):
        DatabaseSecurityContext(
            identity=identity,
        )


@pytest.mark.asyncio
async def test_bind_database_security_context(
    session,
    database_context,
):
    """Устанавливает tenant и user параметрами транзакции."""
    await PostgresSecurityContextBinder.bind(
        session,
        database_context,
    )

    assert session.execute.await_count == 2

    role_check = session.execute.await_args_list[0]

    assert "session_user" in str(role_check.args[0])
    assert "current_user" in str(role_check.args[0])

    context_call = session.execute.await_args_list[1]

    assert_security_context_statement(
        context_call.args[0],
        tenant_id=125,
        user_id=408,
    )


@pytest.mark.asyncio
async def test_binding_requires_active_transaction(
    session,
    database_context,
):
    """Запрещает установку контекста вне транзакции."""
    session.in_transaction.return_value = False

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Active transaction is required",
    ):
        await PostgresSecurityContextBinder.bind(
            session,
            database_context,
        )

    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_binding_rejects_nested_transaction(
    session,
    database_context,
):
    """Запрещает первоначальную установку внутри Savepoint."""
    session.in_nested_transaction.return_value = True

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Security context requires root transaction",
    ):
        await PostgresSecurityContextBinder.bind(
            session,
            database_context,
        )

    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_binding_rejects_inactive_transaction(
    session,
    database_context,
):
    """Запрещает использование повреждённой транзакции."""
    session.is_active = False

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Database transaction is inactive",
    ):
        await PostgresSecurityContextBinder.bind(
            session,
            database_context,
        )

    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_binding_requires_database_context(session):
    """Запрещает установку отсутствующего контекста."""
    with pytest.raises(
        DatabaseSecurityContextError,
        match="Database security context is required",
    ):
        await PostgresSecurityContextBinder.bind(
            session,
            None,
        )

    session.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("session_role", "current_role"),
    [
        ("postgres", "postgres"),
        ("ai_test", "ai_test"),
        ("ai_execution", "ai_execution"),
        ("ai_maintenance", "ai_maintenance"),
        ("ai_schema_owner", "ai_schema_owner"),
        ("ai_migrator", "ai_schema_owner"),
        ("postgres", "ai_api"),
        ("ai_api", "ai_execution"),
    ],
)
async def test_binding_rejects_unexpected_database_role(
    session,
    database_context,
    session_role,
    current_role,
):
    """Запрещает использование неподходящего Connection Pool."""
    session.execute.return_value.one.return_value = MagicMock(
        session_role=session_role,
        current_role=current_role,
        row_security="on",
    )

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Unexpected database runtime role",
    ):
        await PostgresSecurityContextBinder.bind(
            session,
            database_context,
        )

    assert session.execute.await_count == 1


@pytest.mark.asyncio
async def test_binding_rejects_disabled_row_security(
    session,
    database_context,
):
    """Запрещает работу с выключенным row_security."""
    session.execute.return_value.one.return_value = MagicMock(
        session_role="ai_api",
        current_role="ai_api",
        row_security="off",
    )

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Database row security is disabled",
    ):
        await PostgresSecurityContextBinder.bind(
            session,
            database_context,
        )

    assert session.execute.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tenant_id",
    [125, 126],
)
async def test_security_context_cannot_be_rebound(
    session,
    database_context,
    tenant_id,
):
    """Запрещает повторную установку контекста одной транзакции."""
    await PostgresSecurityContextBinder.bind(
        session,
        database_context,
    )

    another_context = DatabaseSecurityContext(
        identity=ResearchIdentity(
            tenant_id=tenant_id,
            user_id=408,
        ),
    )

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Database security context is already bound",
    ):
        await PostgresSecurityContextBinder.bind(
            session,
            another_context,
        )

    assert session.execute.await_count == 2


@pytest.mark.asyncio
async def test_new_transaction_accepts_another_context(
    session,
    database_context,
):
    """Разрешает установку контекста новой корневой транзакции."""
    await PostgresSecurityContextBinder.bind(
        session,
        database_context,
    )

    # Имитируем создание новой корневой транзакции.
    session.sync_session.get_transaction.return_value = object()

    another_context = DatabaseSecurityContext(
        identity=ResearchIdentity(
            tenant_id=126,
            user_id=409,
        ),
    )

    await PostgresSecurityContextBinder.bind(
        session,
        another_context,
    )

    assert session.execute.await_count == 4

    context_call = session.execute.await_args

    assert_security_context_statement(
        context_call.args[0],
        tenant_id=126,
        user_id=409,
    )


@pytest.mark.asyncio
async def test_binding_requires_root_transaction_object(
    session,
    database_context,
):
    """Отклоняет Session без объекта корневой транзакции."""
    session.sync_session.get_transaction.return_value = None

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Active root transaction is required",
    ):
        await PostgresSecurityContextBinder.bind(
            session,
            database_context,
        )

    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_binding_cannot_be_retried_in_same_transaction(
    session,
    database_context,
):
    """Требует завершения транзакции после ошибки установки."""
    session.execute.return_value.one.return_value = MagicMock(
        session_role="postgres",
        current_role="postgres",
        row_security="on",
    )

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Unexpected database runtime role",
    ):
        await PostgresSecurityContextBinder.bind(
            session,
            database_context,
        )

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Database security context is already bound",
    ):
        await PostgresSecurityContextBinder.bind(
            session,
            database_context,
        )

    assert session.execute.await_count == 1
