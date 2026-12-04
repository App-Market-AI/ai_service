from collections.abc import AsyncGenerator
from typing import Protocol

from src.application.schemas import (
    CancelRunDTO,
    CancelRunResponseDTO,
    GetRunDTO,
    GetRunResponseDTO,
    RunEventDTO,
    StartResearchDTO,
    StartResearchResponseDTO,
    WatchRunDTO,
)


class StartResearchUseCase(Protocol):
    """Интерфейс создания аналитического исследования."""

    async def execute(
        self,
        request: StartResearchDTO,
    ) -> StartResearchResponseDTO:
        """Создаёт или возвращает существующее исследование."""
        ...


class GetRunUseCase(Protocol):
    """Интерфейс получения состояния исследования."""

    async def execute(
        self,
        request: GetRunDTO,
    ) -> GetRunResponseDTO:
        """Возвращает доступное пользователю исследование."""
        ...


class CancelRunUseCase(Protocol):
    """Интерфейс отмены аналитического исследования."""

    async def execute(
        self,
        request: CancelRunDTO,
    ) -> CancelRunResponseDTO:
        """Запрашивает отмену исследования."""
        ...


class WatchRunUseCase(Protocol):
    """Интерфейс получения потока событий исследования."""

    def execute(
        self,
        request: WatchRunDTO,
    ) -> AsyncGenerator[RunEventDTO, None]:  # noqa: UP043
        """Возвращает асинхронный поток событий."""
        ...
