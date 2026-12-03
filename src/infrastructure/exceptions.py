class InfrastructureError(Exception):
    """Базовое исключение инфраструктурного слоя."""


class ResourceNotInitializedError(InfrastructureError):
    """Инфраструктурный ресурс не инициализирован."""


class ResourceConnectionError(InfrastructureError):
    """Не удалось установить подключение к ресурсу."""
