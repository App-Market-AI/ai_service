from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from src.domain.research.events import ResearchEvent
from src.domain.research.identity import ResearchIdentity
from src.domain.research.metrics import ResearchMetric
from src.domain.research.models import ResearchRun


@dataclass(frozen=True, slots=True)
class ExistingResearch:
    """Минимальные данные для проверки идемпотентности."""

    run_id: UUID

    request_id: UUID

    identity: ResearchIdentity

    payload_hash: bytes

    payload_schema_version: int

    status: str


class ResearchRepositoryPort(Protocol):
    """Интерфейс хранения аналитических исследований."""

    async def create(
        self,
        run: ResearchRun,
    ) -> None:
        """Создаёт новое принятое исследование."""
        ...

    async def get(
        self,
        *,
        run_id: UUID,
        identity: ResearchIdentity,
    ) -> ResearchRun | None:
        """Возвращает исследование его владельцу."""
        ...

    async def find_by_request_id(
        self,
        *,
        tenant_id: int,
        request_id: UUID,
    ) -> ExistingResearch | None:
        """Находит существующий ключ идемпотентности."""
        ...

    async def get_for_update(
        self,
        *,
        run_id: UUID,
        identity: ResearchIdentity,
    ) -> ResearchRun | None:
        """Получает исследование с блокировкой строки."""
        ...

    async def get_for_worker_update(
        self,
        *,
        run_id: UUID,
        tenant_id: int,
        worker_id: str,
        fence: int,
    ) -> ResearchRun:
        """Блокирует Run и проверяет право Worker на запись."""
        ...

    async def update(
        self,
        *,
        previous: ResearchRun,
        updated: ResearchRun,
    ) -> None:
        """Сохраняет изменённое состояние заблокированного Run."""
        ...

    async def database_now(self) -> datetime:
        """Возвращает текущее время PostgreSQL."""
        ...


class ResearchEventRepositoryPort(Protocol):
    """Интерфейс хранения durable событий."""

    async def append(
        self,
        event: ResearchEvent,
    ) -> None:
        """Добавляет событие к заблокированному исследованию."""
        ...

    async def list_after(
        self,
        *,
        run_id: UUID,
        identity: ResearchIdentity,
        after_seq: int,
        limit: int = 100,
    ) -> tuple[ResearchEvent, ...]:
        """Возвращает события после указанного cursor."""
        ...


class ResearchResultRepositoryPort(Protocol):
    """Интерфейс хранения терминальных результатов."""

    async def save(
        self,
        run: ResearchRun,
    ) -> None:
        """Сохраняет терминальный Answer и Usage."""
        ...


class ResearchMetricRepositoryPort(Protocol):
    """Интерфейс хранения аналитических фактов."""

    async def add(
        self,
        metric: ResearchMetric,
    ) -> None:
        """Сохраняет неизменяемую аналитическую метрику."""
        ...

    async def list_by_run(
        self,
        *,
        run_id: UUID,
        identity: ResearchIdentity,
    ) -> tuple[ResearchMetric, ...]:
        """Возвращает метрики исследования его владельцу."""
        ...
