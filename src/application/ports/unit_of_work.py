from types import TracebackType
from typing import Protocol, Self

from src.application.ports.capacity_rebalancer import (
    CapacityRebalancerRepositoryPort,
)
from src.application.ports.capacity_repository import (
    CapacityRepositoryPort,
)
from src.application.ports.research_repository import (
    ResearchEventRepositoryPort,
    ResearchMetricRepositoryPort,
    ResearchRepositoryPort,
    ResearchResultRepositoryPort,
)
from src.domain.security.context import SecurityContext


class UnitOfWorkPort(Protocol):
    """Транзакционная граница прикладной операции."""

    @property
    def research(self) -> ResearchRepositoryPort:
        """Возвращает Repository исследований."""
        ...

    @property
    def events(self) -> ResearchEventRepositoryPort:
        """Возвращает Repository событий."""
        ...

    @property
    def results(self) -> ResearchResultRepositoryPort:
        """Возвращает Repository результатов."""
        ...

    @property
    def metrics(self) -> ResearchMetricRepositoryPort:
        """Возвращает Repository метрик."""
        ...

    @property
    def capacity(self) -> CapacityRepositoryPort:
        """Возвращает Repository capacity."""
        ...

    async def __aenter__(self) -> Self:
        """Открывает транзакцию."""
        ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Завершает транзакцию и освобождает ресурсы."""
        ...

    async def commit(self) -> None:
        """Фиксирует изменения."""
        ...

    async def rollback(self) -> None:
        """Отменяет изменения."""
        ...

    @property
    def capacity_rebalancer(
        self,
    ) -> CapacityRebalancerRepositoryPort:
        """Возвращает repository перераспределения capacity."""
        ...


class UnitOfWorkFactoryPort(Protocol):
    """Создаёт независимый Unit of Work."""

    def __call__(self) -> UnitOfWorkPort:
        """Возвращает новую транзакционную границу."""
        ...


class SecureUnitOfWorkFactoryPort(Protocol):
    """Создаёт Unit of Work с доверенным контекстом безопасности."""

    def __call__(
        self,
        *,
        security_context: SecurityContext,
    ) -> UnitOfWorkPort:
        """Возвращает защищённую транзакционную границу."""
        ...
