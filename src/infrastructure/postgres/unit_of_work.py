from types import TracebackType
from typing import Self

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)

from src.domain.research.persistence_errors import (
    UnitOfWorkStateError,
)
from src.infrastructure.postgres.repositories.base import (
    LOCKED_RUNS_KEY,
)
from src.infrastructure.postgres.repositories.capacity import (
    CapacityRepository,
)
from src.infrastructure.postgres.repositories.capacity_rebalancer import (
    CapacityRebalancerRepository,
)
from src.infrastructure.postgres.repositories.research_event_repository import (
    ResearchEventRepository,
)
from src.infrastructure.postgres.repositories.research_metric_repository import (
    ResearchMetricRepository,
)
from src.infrastructure.postgres.repositories.research_repository import (
    ResearchRepository,
)
from src.infrastructure.postgres.repositories.research_result_repository import (
    ResearchResultRepository,
)


class PostgresUnitOfWork:
    """Управляет единой PostgreSQL-транзакцией."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        statement_timeout_ms: int = 2000,
        lock_timeout_ms: int = 500,
        retention_days: int = 30,
    ) -> None:
        if statement_timeout_ms <= 0:
            raise ValueError("Invalid statement timeout")

        if lock_timeout_ms <= 0:
            raise ValueError("Invalid lock timeout")

        if retention_days <= 0:
            raise ValueError("Invalid retention period")

        self._session_factory = session_factory

        self._statement_timeout_ms = statement_timeout_ms

        self._lock_timeout_ms = lock_timeout_ms

        self._retention_days = retention_days

        self._session: AsyncSession | None = None

        self._entered = False
        self._completed = False

        self._research: ResearchRepository | None = None

        self._events: ResearchEventRepository | None = None

        self._results: ResearchResultRepository | None = None

        self._metrics: ResearchMetricRepository | None = None

        self._capacity: CapacityRepository | None = None

        self._capacity_rebalancer: CapacityRebalancerRepository | None = None

    async def _initialize_transaction(
        self,
        session: AsyncSession,
    ) -> None:
        """Выполняет дополнительную инициализацию транзакции."""
        return

    def _require_session(
        self,
    ) -> AsyncSession:
        """Возвращает активную транзакционную Session."""
        if self._session is None or not self._entered or self._completed:
            raise UnitOfWorkStateError("Unit of Work is not active")

        return self._session

    @property
    def research(self) -> ResearchRepository:
        """Возвращает Repository исследований."""
        self._require_session()

        if self._research is None:
            raise UnitOfWorkStateError("Research repository is unavailable")

        return self._research

    @property
    def events(self) -> ResearchEventRepository:
        """Возвращает Repository событий."""
        self._require_session()

        if self._events is None:
            raise UnitOfWorkStateError("Event repository is unavailable")

        return self._events

    @property
    def results(self) -> ResearchResultRepository:
        """Возвращает Repository результатов."""
        self._require_session()

        if self._results is None:
            raise UnitOfWorkStateError("Result repository is unavailable")

        return self._results

    @property
    def metrics(self) -> ResearchMetricRepository:
        """Возвращает Repository метрик."""
        self._require_session()

        if self._metrics is None:
            raise UnitOfWorkStateError("Metric repository is unavailable")

        return self._metrics

    @property
    def capacity(self) -> CapacityRepository:
        """Возвращает Repository capacity."""
        self._require_session()

        if self._capacity is None:
            raise UnitOfWorkStateError("Capacity repository is unavailable")

        return self._capacity

    @property
    def capacity_rebalancer(self) -> CapacityRebalancerRepository:
        """Возвращает Repository перераспределения capacity."""
        self._require_session()

        if self._capacity_rebalancer is None:
            raise UnitOfWorkStateError("Capacity rebalancer repository is unavailable")

        return self._capacity_rebalancer

    async def __aenter__(self) -> Self:
        """Открывает транзакцию и создаёт Repository."""
        if self._entered:
            raise UnitOfWorkStateError("Unit of Work cannot be reused")

        self._entered = True

        session = self._session_factory()

        self._session = session

        try:
            await session.begin()

            await session.execute(
                text(
                    """
                    SELECT set_config(
                        'lock_timeout',
                        :value,
                        true
                    )
                    """
                ),
                {
                    "value": (f"{self._lock_timeout_ms}ms"),
                },
            )

            await session.execute(
                text(
                    """
                    SELECT set_config(
                        'lock_timeout',
                        :value,
                        true
                    )
                    """
                ),
                {
                    "value": (f"{self._lock_timeout_ms}ms"),
                },
            )

            # Дополнительная инициализация текущей транзакции.
            await self._initialize_transaction(session)

            self._research = ResearchRepository(
                session,
                retention_days=self._retention_days,
            )

            self._events = ResearchEventRepository(
                session,
            )

            self._results = ResearchResultRepository(
                session,
            )

            self._metrics = ResearchMetricRepository(
                session,
            )

            self._capacity = CapacityRepository(
                session,
            )

            self._capacity_rebalancer = CapacityRebalancerRepository(
                session,
            )

            return self

        except BaseException:
            try:
                await session.close()

            finally:
                self._session = None
                self._completed = True

            raise

    async def commit(self) -> None:
        """Фиксирует все изменения текущей транзакции."""
        session = self._require_session()

        await session.commit()

        session.info.pop(
            LOCKED_RUNS_KEY,
            None,
        )

        self._completed = True

    async def rollback(self) -> None:
        """Откатывает текущую транзакцию."""
        session = self._require_session()

        await session.rollback()

        session.info.pop(
            LOCKED_RUNS_KEY,
            None,
        )

        self._completed = True

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Откатывает незавершённую транзакцию и закрывает Session."""
        session = self._session

        if session is None:
            return

        try:
            if session.in_transaction():
                await session.rollback()

        finally:
            try:
                session.info.pop(
                    LOCKED_RUNS_KEY,
                    None,
                )

                await session.close()

            finally:
                self._session = None

                self._completed = True

                self._research = None
                self._events = None
                self._results = None
                self._metrics = None
                self._capacity = None
                self._capacity_rebalancer = None


class PostgresUnitOfWorkFactory:
    """Создаёт независимые PostgreSQL Unit of Work."""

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

    def __call__(self) -> PostgresUnitOfWork:
        """Создаёт новую транзакционную границу."""
        return PostgresUnitOfWork(
            session_factory=self._session_factory,
            statement_timeout_ms=(self._statement_timeout_ms),
            lock_timeout_ms=self._lock_timeout_ms,
            retention_days=self._retention_days,
        )
