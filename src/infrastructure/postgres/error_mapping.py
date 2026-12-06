from typing import Final

from sqlalchemy.exc import DBAPIError

from src.domain.research.errors import (
    DeadlineExceededError,
    ServiceUnavailableError,
)

RESEARCH_REQUEST_UNIQUE_CONSTRAINT: Final[str] = "uq_ai_research_runs_tenant_id"


def get_sqlstate(
    exc: DBAPIError,
) -> str | None:
    """Извлекает PostgreSQL SQLSTATE без раскрытия SQL."""
    sqlstate = getattr(
        exc.orig,
        "sqlstate",
        None,
    )

    if isinstance(sqlstate, str):
        return sqlstate

    return None


def get_constraint_name(
    exc: DBAPIError,
) -> str | None:
    """Извлекает название нарушенного ограничения PostgreSQL."""
    original = exc.orig

    # Некоторые драйверы предоставляют имя ограничения напрямую.
    constraint_name = getattr(
        original,
        "constraint_name",
        None,
    )

    if isinstance(constraint_name, str):
        return constraint_name

    # SQLAlchemy asyncpg adapter может хранить исходное
    # исключение PostgreSQL в __cause__.
    cause = getattr(
        original,
        "__cause__",
        None,
    )

    constraint_name = getattr(
        cause,
        "constraint_name",
        None,
    )

    if isinstance(constraint_name, str):
        return constraint_name

    return None


def is_research_duplicate_request(
    exc: DBAPIError,
) -> bool:
    """Проверяет конфликт ключа идемпотентности исследования."""
    return (
        get_sqlstate(exc) == "23505"
        and get_constraint_name(exc) == RESEARCH_REQUEST_UNIQUE_CONSTRAINT
    )


def map_postgres_error(
    exc: DBAPIError,
) -> Exception | None:
    """Преобразует временные ошибки PostgreSQL."""
    sqlstate = get_sqlstate(exc)

    if sqlstate == "57014":
        return DeadlineExceededError()

    if sqlstate in {
        "55P03",
        "40001",
        "40P01",
    }:
        return ServiceUnavailableError(
            retry_after_seconds=1,
        )

    if exc.connection_invalidated or (
        sqlstate is not None and sqlstate.startswith("08")
    ):
        return ServiceUnavailableError(
            retry_after_seconds=1,
        )

    return None
