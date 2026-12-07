import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql import Select, visitors
from sqlalchemy.sql.functions import Function

from src.infrastructure.postgres.repositories.finalization_security_queries import (
    COLUMN_PRIVILEGES_QUERY,
    FORBIDDEN_TABLE_ACCESS_QUERY,
    RELATION_SECURITY_QUERY,
    RLS_POLICIES_QUERY,
    ROLE_ATTRIBUTES_QUERY,
    SCHEMA_PRIVILEGES_QUERY,
    SECURITY_TRIGGER_QUERY,
    TABLE_PRIVILEGE_QUERY,
)


def compile_query(
    query: Select,
) -> str:
    """Компилирует SQLAlchemy Query для PostgreSQL."""
    compiled = query.compile(
        dialect=postgresql.dialect(),
    )

    return str(compiled)


@pytest.mark.parametrize(
    "query",
    [
        ROLE_ATTRIBUTES_QUERY,
        SCHEMA_PRIVILEGES_QUERY,
        RELATION_SECURITY_QUERY,
        TABLE_PRIVILEGE_QUERY,
        COLUMN_PRIVILEGES_QUERY,
        RLS_POLICIES_QUERY,
        SECURITY_TRIGGER_QUERY,
        FORBIDDEN_TABLE_ACCESS_QUERY,
    ],
)
def test_security_query_uses_sqlalchemy_select(query):
    """Использует SQLAlchemy Select вместо сырого SQL."""
    assert isinstance(
        query,
        Select,
    )


def test_role_attributes_query():
    """Проверяет атрибуты текущей PostgreSQL-роли."""
    sql = compile_query(
        ROLE_ATTRIBUTES_QUERY,
    )

    assert "pg_catalog.pg_roles" in sql

    assert "rolinherit" in sql
    assert "rolcanlogin" in sql
    assert "rolsuper" in sql
    assert "rolcreatedb" in sql
    assert "rolcreaterole" in sql
    assert "rolreplication" in sql
    assert "rolbypassrls" in sql

    assert "CURRENT_USER" in sql


def test_schema_privileges_query():
    """Проверяет привилегии рабочей PostgreSQL-схемы."""
    sql = compile_query(
        SCHEMA_PRIVILEGES_QUERY,
    )

    assert "has_schema_privilege" in sql

    assert "can_use_public" in sql

    assert "can_create_public" in sql

    assert "CURRENT_USER" in sql


def test_relation_security_query():
    """Проверяет владельца таблицы и FORCE RLS."""
    sql = compile_query(
        RELATION_SECURITY_QUERY,
    )

    assert "pg_catalog.pg_class" in sql

    assert "pg_catalog.pg_namespace" in sql

    assert "relrowsecurity" in sql

    assert "relforcerowsecurity" in sql

    assert "pg_get_userbyid" in sql

    assert "CAST" in sql

    assert "relkind" in sql


def test_table_privileges_query():
    """Проверяет табличные привилегии текущей роли."""
    sql = compile_query(
        TABLE_PRIVILEGE_QUERY,
    )

    assert "has_table_privilege" in sql

    assert "table_name" in sql

    assert "privilege" in sql


def test_column_privileges_query():
    """Проверяет эффективные привилегии колонок."""
    sql = compile_query(
        COLUMN_PRIVILEGES_QUERY,
    )

    assert "pg_catalog.pg_attribute" in sql

    assert "pg_catalog.pg_class" in sql

    assert "pg_catalog.pg_namespace" in sql

    assert "has_column_privilege" in sql

    assert "column_name" in sql

    assert "attisdropped" in sql

    assert "attnum" in sql


def test_rls_policies_query():
    """Проверяет RLS Policies текущей роли и PUBLIC."""
    sql = compile_query(
        RLS_POLICIES_QUERY,
    )

    assert "pg_catalog.pg_policies" in sql

    assert "policyname" in sql

    assert "CURRENT_USER" in sql

    assert "ANY" in sql


def test_security_trigger_query():
    """Проверяет состояние триггера и его функции."""
    sql = compile_query(
        SECURITY_TRIGGER_QUERY,
    )

    assert "pg_catalog.pg_trigger" in sql

    assert "pg_catalog.pg_class" in sql

    assert "pg_catalog.pg_proc" in sql

    assert "function_namespace" in sql

    assert "function_name" in sql

    assert "function_schema" in sql

    assert "function_owner" in sql

    assert "security_definer" in sql


def test_trigger_state_is_explicitly_cast_to_text():
    """Преобразует внутренний PostgreSQL char в TEXT."""
    sql = compile_query(
        SECURITY_TRIGGER_QUERY,
    )

    assert "CAST(pg_catalog.pg_trigger.tgenabled AS TEXT)" in sql

    assert "AS enabled" in sql


def test_security_trigger_excludes_internal_triggers():
    """Не использует внутренние PostgreSQL-триггеры."""
    sql = compile_query(
        SECURITY_TRIGGER_QUERY,
    )

    assert "tgisinternal IS false" in sql


def test_forbidden_table_access_query():
    """Проверяет табличные и колоночные привилегии."""
    functions = [
        element
        for element in visitors.iterate(
            FORBIDDEN_TABLE_ACCESS_QUERY,
        )
        if isinstance(element, Function)
    ]

    function_names = [function.name for function in functions]

    assert (
        function_names.count(
            "has_any_column_privilege",
        )
        == 4
    )

    assert (
        function_names.count(
            "has_table_privilege",
        )
        == 3
    )

    compiled = FORBIDDEN_TABLE_ACCESS_QUERY.compile(
        dialect=postgresql.dialect(),
    )

    assert set(compiled.params.values()) == {
        "SELECT",
        "INSERT",
        "UPDATE",
        "REFERENCES",
        "DELETE",
        "TRUNCATE",
        "TRIGGER",
        None,
    }

    assert "has_forbidden_access" in (FORBIDDEN_TABLE_ACCESS_QUERY.selected_columns)


@pytest.mark.parametrize(
    ("query", "parameters"),
    [
        (
            RELATION_SECURITY_QUERY,
            {"table_name"},
        ),
        (
            TABLE_PRIVILEGE_QUERY,
            {
                "table_name",
                "privilege",
            },
        ),
        (
            COLUMN_PRIVILEGES_QUERY,
            {
                "table_name",
                "privilege",
            },
        ),
        (
            RLS_POLICIES_QUERY,
            {"table_name"},
        ),
        (
            SECURITY_TRIGGER_QUERY,
            {
                "table_name",
                "trigger_name",
            },
        ),
        (
            FORBIDDEN_TABLE_ACCESS_QUERY,
            {"table_name"},
        ),
    ],
)
def test_security_queries_support_named_parameters(
    query,
    parameters,
):
    """Использует bind parameters для динамических значений."""
    compiled = query.compile(
        dialect=postgresql.dialect(),
    )

    assert parameters.issubset(
        compiled.params,
    )
