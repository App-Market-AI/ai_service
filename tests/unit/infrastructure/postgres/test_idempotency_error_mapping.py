from unittest.mock import Mock

import pytest
from sqlalchemy.exc import IntegrityError

from src.infrastructure.postgres.error_mapping import (
    RESEARCH_REQUEST_UNIQUE_CONSTRAINT,
    get_constraint_name,
    is_research_duplicate_request,
)


def build_integrity_error(
    *,
    sqlstate="23505",
    constraint_name=None,
    wrapped=False,
):
    """Создаёт тестовую ошибку PostgreSQL."""
    original = Mock(
        spec=["sqlstate", "constraint_name", "__cause__"],
    )

    original.sqlstate = sqlstate

    original.constraint_name = None

    original.__cause__ = None

    if wrapped:
        original.__cause__ = Mock(
            constraint_name=constraint_name,
        )

    else:
        original.constraint_name = constraint_name

    return IntegrityError(
        statement=None,
        params=None,
        orig=original,
    )


def test_constraint_name_from_original_error():
    """Извлекает имя ограничения из исходного исключения."""
    error = build_integrity_error(
        constraint_name=RESEARCH_REQUEST_UNIQUE_CONSTRAINT,
    )

    assert get_constraint_name(error) == RESEARCH_REQUEST_UNIQUE_CONSTRAINT


def test_constraint_name_from_wrapped_error():
    """Извлекает имя ограничения из исключения asyncpg."""
    error = build_integrity_error(
        constraint_name=RESEARCH_REQUEST_UNIQUE_CONSTRAINT,
        wrapped=True,
    )

    assert get_constraint_name(error) == RESEARCH_REQUEST_UNIQUE_CONSTRAINT


def test_missing_constraint_name():
    """Не определяет отсутствующее имя ограничения."""
    error = build_integrity_error()

    assert get_constraint_name(error) is None


@pytest.mark.parametrize(
    "wrapped",
    [False, True],
)
def test_research_duplicate_request_detected(wrapped):
    """Распознаёт конфликт ключа идемпотентности."""
    error = build_integrity_error(
        constraint_name=RESEARCH_REQUEST_UNIQUE_CONSTRAINT,
        wrapped=wrapped,
    )

    assert is_research_duplicate_request(error)


@pytest.mark.parametrize(
    "constraint_name",
    [
        None,
        "pk_ai_research_runs",
        "pk_ai_run_events",
        "pk_ai_run_metrics",
        "unknown_constraint",
    ],
)
def test_other_unique_constraints_are_not_idempotency_conflicts(
    constraint_name,
):
    """Не преобразует посторонние UNIQUE violations."""
    error = build_integrity_error(
        constraint_name=constraint_name,
    )

    assert not is_research_duplicate_request(error)


@pytest.mark.parametrize(
    "sqlstate",
    [
        "23503",
        "23514",
        "42501",
        "40001",
        None,
    ],
)
def test_other_sqlstates_are_not_idempotency_conflicts(sqlstate):
    """Не преобразует посторонние ошибки PostgreSQL."""
    error = build_integrity_error(
        sqlstate=sqlstate,
        constraint_name=RESEARCH_REQUEST_UNIQUE_CONSTRAINT,
    )

    assert not is_research_duplicate_request(error)
