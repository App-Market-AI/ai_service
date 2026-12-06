from typing import Protocol

from src.domain.research.scheduling import (
    SchedulerCandidate,
    SchedulerPolicy,
)


class SchedulerRepositoryPort(Protocol):
    """Определяет операции выбора исследований."""

    async def find_candidate(
        self,
        *,
        policy: SchedulerPolicy,
    ) -> SchedulerCandidate | None:
        """Возвращает следующий доступный кандидат."""
        ...
