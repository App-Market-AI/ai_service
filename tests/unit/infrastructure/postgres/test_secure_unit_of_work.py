from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from src.domain.research.identity import ResearchIdentity
from src.domain.research.persistence_errors import (
    UnitOfWorkStateError,
)
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import (
    SecurityPermissionDeniedError,
    UnauthenticatedError,
)
from src.domain.security.identity import ServiceIdentity
from src.infrastructure.postgres.secure_unit_of_work import (
    SecureApplicationPostgresUnitOfWork,
    SecureApplicationPostgresUnitOfWorkFactory,
)
from src.infrastructure.postgres.security_context import (
    DatabaseSecurityContextError,
    PostgresSecurityContextBinder,
)


@pytest.fixture
def backend_context():
    """Создаёт доверенный контекст Backend Service."""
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
    """Создаёт доверенный контекст Worker."""
    return SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject="worker-01",
        ),
        worker_id="worker-01",
    )


@pytest.fixture
def session():
    """Создаёт тестовую Session с открываемой транзакцией."""
    session = MagicMock()

    session.info = {}

    session.begin = AsyncMock()

    session.execute = AsyncMock()

    session.commit = AsyncMock()

    session.rollback = AsyncMock()

    session.close = AsyncMock()

    session.in_transaction.return_value = True

    return session


@pytest.fixture
def session_factory(session):
    """Создаёт тестовую фабрику SQLAlchemy Session."""
    return MagicMock(
        return_value=session,
    )


@pytest.fixture
def secure_factory(session_factory):
    """Создаёт фабрику защищённых Unit of Work."""
    return SecureApplicationPostgresUnitOfWorkFactory(
        session_factory=session_factory,
    )


@pytest.fixture
def binder(monkeypatch):
    """Подменяет установку контекста контролируемым вызовом."""
    binder = AsyncMock()

    monkeypatch.setattr(
        PostgresSecurityContextBinder,
        "bind",
        binder,
    )

    return binder


def test_secure_factory_creates_independent_units(
    secure_factory,
    backend_context,
):
    """Создаёт отдельный UoW для каждого вызова фабрики."""
    first = secure_factory(
        security_context=backend_context,
    )

    second = secure_factory(
        security_context=backend_context,
    )

    assert isinstance(
        first,
        SecureApplicationPostgresUnitOfWork,
    )

    assert isinstance(
        second,
        SecureApplicationPostgresUnitOfWork,
    )

    assert first is not second


def test_secure_factory_requires_authenticated_context(
    secure_factory,
    session_factory,
):
    """Запрещает создание UoW без доверенного контекста."""
    with pytest.raises(UnauthenticatedError):
        secure_factory(
            security_context=None,
        )

    session_factory.assert_not_called()


def test_worker_cannot_create_public_api_unit_of_work(
    secure_factory,
    worker_context,
    session_factory,
):
    """Запрещает Worker использовать пользовательский UoW."""
    with pytest.raises(SecurityPermissionDeniedError):
        secure_factory(
            security_context=worker_context,
        )

    session_factory.assert_not_called()


@pytest.mark.asyncio
async def test_secure_uow_binds_context_before_repositories(
    secure_factory,
    backend_context,
    session,
    binder,
):
    """Устанавливает Security Context до создания Repository."""
    uow = secure_factory(
        security_context=backend_context,
    )

    async def bind_context(
        bound_session,
        database_context,
    ):
        """Проверяет порядок инициализации защищённой транзакции."""
        assert bound_session is session

        session.begin.assert_awaited_once()

        # Оба timeout устанавливаются одним SQL-запросом.
        assert session.execute.await_count == 1

        timeout_call = session.execute.await_args

        statement = timeout_call.args[0]

        expressions = list(statement.selected_columns)

        assert len(expressions) == 2

        statement_timeout = expressions[0].compile(
            dialect=postgresql.dialect(),
        )

        lock_timeout = expressions[1].compile(
            dialect=postgresql.dialect(),
        )

        assert "set_config(" in str(statement_timeout)
        assert "set_config(" in str(lock_timeout)

        assert tuple(statement_timeout.params.values()) == (
            "statement_timeout",
            f"{uow._statement_timeout_ms}ms",
            True,
        )

        assert tuple(lock_timeout.params.values()) == (
            "lock_timeout",
            f"{uow._lock_timeout_ms}ms",
            True,
        )

        assert database_context.identity == (backend_context.research_identity)

        # До завершения Binder Repository недоступны.
        with pytest.raises(UnitOfWorkStateError):
            _ = uow.research

    binder.side_effect = bind_context

    async with uow:
        assert uow.research is not None

        assert uow.events is not None

        assert uow.results is not None

        assert uow.metrics is not None

        assert uow.capacity is not None

        assert uow.capacity_rebalancer is not None

    binder.assert_awaited_once()

    session.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_secure_uow_closes_session_when_binding_fails(
    secure_factory,
    backend_context,
    session,
    binder,
):
    """Закрывает Session при ошибке установки контекста."""
    binder.side_effect = DatabaseSecurityContextError(
        "Unexpected database runtime role"
    )

    uow = secure_factory(
        security_context=backend_context,
    )

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Unexpected database runtime role",
    ):
        async with uow:
            pytest.fail("Unit of Work must not be entered")

    session.begin.assert_awaited_once()

    binder.assert_awaited_once()

    session.close.assert_awaited_once()

    session.commit.assert_not_awaited()

    with pytest.raises(UnitOfWorkStateError):
        _ = uow.research


@pytest.mark.asyncio
async def test_secure_uow_supports_commit(
    secure_factory,
    backend_context,
    session,
    binder,
):
    """Сохраняет существующее поведение commit."""
    async with secure_factory(
        security_context=backend_context,
    ) as uow:
        session.commit.side_effect = lambda: session.in_transaction.configure_mock(
            return_value=False,
        )

        await uow.commit()

        with pytest.raises(UnitOfWorkStateError):
            _ = uow.research

    binder.assert_awaited_once()

    session.commit.assert_awaited_once()

    session.close.assert_awaited_once()

    session.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_secure_uow_rolls_back_uncommitted_transaction(
    secure_factory,
    backend_context,
    session,
    binder,
):
    """Откатывает транзакцию без явного commit."""
    async with secure_factory(
        security_context=backend_context,
    ):
        pass

    binder.assert_awaited_once()

    session.rollback.assert_awaited_once()

    session.close.assert_awaited_once()

    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_secure_uow_rolls_back_after_exception(
    secure_factory,
    backend_context,
    session,
    binder,
):
    """Откатывает транзакцию после ошибки приложения."""
    with pytest.raises(
        RuntimeError,
        match="Application failure",
    ):
        async with secure_factory(
            security_context=backend_context,
        ):
            raise RuntimeError("Application failure")

    binder.assert_awaited_once()

    session.rollback.assert_awaited_once()

    session.close.assert_awaited_once()

    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_secure_uow_cannot_be_reused(
    secure_factory,
    backend_context,
    binder,
):
    """Не допускает повторное открытие завершённого UoW."""
    uow = secure_factory(
        security_context=backend_context,
    )

    async with uow:
        pass

    with pytest.raises(
        UnitOfWorkStateError,
        match="Unit of Work cannot be reused",
    ):
        async with uow:
            pytest.fail("Unit of Work must not be reused")

    binder.assert_awaited_once()


@pytest.mark.asyncio
async def test_secure_factory_does_not_share_security_context(
    secure_factory,
    backend_context,
    binder,
):
    """Не смешивает identity разных Unit of Work."""
    another_context = SecurityContext.for_backend(
        service=backend_context.service,
        identity=ResearchIdentity(
            tenant_id=126,
            user_id=409,
        ),
    )

    async with secure_factory(
        security_context=backend_context,
    ):
        pass

    async with secure_factory(
        security_context=another_context,
    ):
        pass

    contexts = [call.args[1].identity for call in binder.await_args_list]

    assert contexts == [
        ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
        ResearchIdentity(
            tenant_id=126,
            user_id=409,
        ),
    ]
