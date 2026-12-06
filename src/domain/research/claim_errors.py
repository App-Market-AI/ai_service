class ClaimError(RuntimeError):
    """Базовая ошибка назначения исследования."""


class ClaimIdempotencyConflictError(ClaimError):
    """Команда повторена с изменёнными параметрами."""


class ClaimLeaseLostError(ClaimError):
    """Ранее выданное назначение больше не принадлежит Worker."""


class ClaimReceiptExpiredError(ClaimError):
    """Срок действия сохранённой команды истёк."""


class ClaimConsistencyError(ClaimError):
    """Обнаружено нарушение согласованности назначения."""
