from sqlalchemy.exc import DBAPIError

from src.domain.research.errors import (
    DeadlineExceededError,
    ServiceUnavailableError,
)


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
