from enum import StrEnum


class AppEnvironment(StrEnum):
    """Окружение приложения."""

    DEVELOPMENT = "development"
    TESTING = "testing"
    STAGING = "staging"
    PRODUCTION = "production"


class ProcessRole(StrEnum):
    """Роль процесса AI Service."""

    API = "api"
    WORKER = "worker"
    SWEEPER = "sweeper"
    MIGRATE = "migrate"


class LogLevel(StrEnum):
    """Допустимые уровни логирования."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class LLMProvider(StrEnum):
    """Поддерживаемые провайдеры языковых моделей."""

    OPENROUTER = "openrouter"
