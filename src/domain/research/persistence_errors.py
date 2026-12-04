class ResearchPersistenceError(RuntimeError):
    """Базовая ошибка хранения исследований."""


class ResearchDataIntegrityError(ResearchPersistenceError):
    """Обнаружено нарушение целостности сохранённых данных."""


class ResearchTransactionRequiredError(ResearchPersistenceError):
    """Операция требует активной транзакции."""


class ResearchLockRequiredError(ResearchPersistenceError):
    """Операция требует блокировки родительского исследования."""


class ResearchConcurrentUpdateError(ResearchPersistenceError):
    """Состояние исследования изменилось конкурентной операцией."""


class ResearchDuplicateRequestError(ResearchPersistenceError):
    """Исследование с таким ключом идемпотентности уже существует."""


class ResearchArtifactConflictError(ResearchPersistenceError):
    """Обнаружен конфликт сохранённых артефактов."""


class UnitOfWorkStateError(ResearchPersistenceError):
    """Нарушена транзакционная граница Unit of Work."""
