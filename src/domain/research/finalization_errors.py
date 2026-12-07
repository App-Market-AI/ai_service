class FinalizationError(RuntimeError):
    """Базовая ошибка серверной финализации исследования."""


class FinalizationConsistencyError(FinalizationError):
    """Нарушение согласованности данных при финализации."""


class FinalizationIdempotencyConflictError(FinalizationError):
    """Повтор команды финализации с изменённым содержимым."""


class FinalizationReceiptExpiredError(FinalizationError):
    """Истёк срок хранения результата команды финализации."""


class FinalizationShardChangedError(FinalizationError):
    """Изменилось расположение tenant во время финализации."""


class FinalizationReservationsPendingError(FinalizationError):
    """Исследование содержит незавершённые резервирования."""


class FinalizationOwnershipChangedError(FinalizationError):
    """Владение изменилось непосредственно перед финализацией."""
