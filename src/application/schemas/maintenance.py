from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MaintenanceBatchResult:
    """Содержит статистику одного прохода Sweeper."""

    scanned: int = 0

    cancelled: int = 0

    deadline_exceeded: int = 0

    worker_lost: int = 0

    accounting_pending: int = 0

    skipped: int = 0

    @property
    def finalized(self) -> int:
        """Возвращает количество завершённых исследований."""
        return self.cancelled + self.deadline_exceeded + self.worker_lost
