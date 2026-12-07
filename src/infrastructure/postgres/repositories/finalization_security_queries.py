from typing import Final

from sqlalchemy import (
    Text,
    any_,
    bindparam,
    cast,
    func,
    literal,
    literal_column,
    or_,
    select,
)

from src.infrastructure.postgres.system_catalog import (
    PG_ATTRIBUTE,
    PG_CLASS,
    PG_NAMESPACE,
    PG_POLICIES,
    PG_PROC,
    PG_ROLES,
    PG_TRIGGER,
)

PUBLIC_SCHEMA: Final = "public"


TABLE_NAME = bindparam(
    "table_name",
    type_=Text,
)

PRIVILEGE = bindparam(
    "privilege",
    type_=Text,
)

TRIGGER_NAME = bindparam(
    "trigger_name",
    type_=Text,
)


CURRENT_USER = literal_column(
    "CURRENT_USER",
    type_=Text,
)


# Проверка атрибутов текущей PostgreSQL-роли.
ROLE_ATTRIBUTES_QUERY = (
    select(
        PG_ROLES.c.rolinherit,
        PG_ROLES.c.rolcanlogin,
        PG_ROLES.c.rolsuper,
        PG_ROLES.c.rolcreatedb,
        PG_ROLES.c.rolcreaterole,
        PG_ROLES.c.rolreplication,
        PG_ROLES.c.rolbypassrls,
    )
    .select_from(
        PG_ROLES,
    )
    .where(
        PG_ROLES.c.rolname == CURRENT_USER,
    )
)


# Проверка привилегий текущей роли для схемы public.
SCHEMA_PRIVILEGES_QUERY = select(
    func.has_schema_privilege(
        CURRENT_USER,
        PUBLIC_SCHEMA,
        "USAGE",
    ).label(
        "can_use_public",
    ),
    func.has_schema_privilege(
        CURRENT_USER,
        PUBLIC_SCHEMA,
        "CREATE",
    ).label(
        "can_create_public",
    ),
)


# Проверка владельца таблицы и настроек Row Level Security.
RELATION_SECURITY_QUERY = (
    select(
        PG_CLASS.c.relrowsecurity,
        PG_CLASS.c.relforcerowsecurity,
        func.pg_get_userbyid(
            PG_CLASS.c.relowner,
        ).label(
            "owner",
        ),
    )
    .select_from(
        PG_CLASS.join(
            PG_NAMESPACE,
            PG_NAMESPACE.c.oid == PG_CLASS.c.relnamespace,
        ),
    )
    .where(
        PG_NAMESPACE.c.nspname == PUBLIC_SCHEMA,
        PG_CLASS.c.relname == TABLE_NAME,
        cast(
            PG_CLASS.c.relkind,
            Text,
        ).in_(
            ("r", "p"),
        ),
    )
)


# Проверка табличной привилегии текущей роли.
TABLE_PRIVILEGE_QUERY = select(
    func.has_table_privilege(
        CURRENT_USER,
        TABLE_NAME,
        PRIVILEGE,
    ),
)


# Проверка колоночных привилегий текущей роли.
COLUMN_PRIVILEGES_QUERY = (
    select(
        PG_ATTRIBUTE.c.attname.label(
            "column_name",
        ),
        func.has_column_privilege(
            CURRENT_USER,
            PG_CLASS.c.oid,
            PG_ATTRIBUTE.c.attnum,
            PRIVILEGE,
        ).label(
            "granted",
        ),
    )
    .select_from(
        PG_ATTRIBUTE.join(
            PG_CLASS,
            PG_CLASS.c.oid == PG_ATTRIBUTE.c.attrelid,
        ).join(
            PG_NAMESPACE,
            PG_NAMESPACE.c.oid == PG_CLASS.c.relnamespace,
        ),
    )
    .where(
        PG_NAMESPACE.c.nspname == PUBLIC_SCHEMA,
        PG_CLASS.c.relname == TABLE_NAME,
        PG_ATTRIBUTE.c.attnum > 0,
        PG_ATTRIBUTE.c.attisdropped.is_(False),
    )
)


# Проверка RLS Policies, применимых к текущей PostgreSQL-роли.
RLS_POLICIES_QUERY = (
    select(
        PG_POLICIES.c.policyname,
        PG_POLICIES.c.roles,
    )
    .select_from(
        PG_POLICIES,
    )
    .where(
        PG_POLICIES.c.schemaname == PUBLIC_SCHEMA,
        PG_POLICIES.c.tablename == TABLE_NAME,
        or_(
            CURRENT_USER
            == any_(
                PG_POLICIES.c.roles,
            ),
            literal(
                "public",
            )
            == any_(
                PG_POLICIES.c.roles,
            ),
        ),
    )
)


# Отдельный alias для схемы функции защитного триггера.
FUNCTION_NAMESPACE = PG_NAMESPACE.alias(
    "function_namespace",
)


# Проверка защитного PostgreSQL-триггера и его функции.
SECURITY_TRIGGER_QUERY = (
    select(
        cast(
            PG_TRIGGER.c.tgenabled,
            Text,
        ).label(
            "enabled",
        ),
        PG_PROC.c.proname.label(
            "function_name",
        ),
        PG_PROC.c.prosecdef.label(
            "security_definer",
        ),
        FUNCTION_NAMESPACE.c.nspname.label(
            "function_schema",
        ),
        PG_TRIGGER.c.tgdeferrable.label(
            "deferrable",
        ),
        PG_TRIGGER.c.tginitdeferred.label(
            "initially_deferred",
        ),
        func.pg_get_userbyid(
            PG_PROC.c.proowner,
        ).label(
            "function_owner",
        ),
    )
    .select_from(
        PG_TRIGGER.join(
            PG_CLASS,
            PG_CLASS.c.oid == PG_TRIGGER.c.tgrelid,
        )
        .join(
            PG_NAMESPACE,
            PG_NAMESPACE.c.oid == PG_CLASS.c.relnamespace,
        )
        .join(
            PG_PROC,
            PG_PROC.c.oid == PG_TRIGGER.c.tgfoid,
        )
        .join(
            FUNCTION_NAMESPACE,
            FUNCTION_NAMESPACE.c.oid == PG_PROC.c.pronamespace,
        ),
    )
    .where(
        PG_NAMESPACE.c.nspname == PUBLIC_SCHEMA,
        PG_CLASS.c.relname == TABLE_NAME,
        PG_TRIGGER.c.tgname == TRIGGER_NAME,
        PG_TRIGGER.c.tgisinternal.is_(False),
    )
)


# Проверка наличия любых запрещённых привилегий таблицы.
FORBIDDEN_TABLE_ACCESS_QUERY = select(
    or_(
        func.has_any_column_privilege(
            CURRENT_USER,
            TABLE_NAME,
            "SELECT",
        ),
        func.has_any_column_privilege(
            CURRENT_USER,
            TABLE_NAME,
            "INSERT",
        ),
        func.has_any_column_privilege(
            CURRENT_USER,
            TABLE_NAME,
            "UPDATE",
        ),
        func.has_any_column_privilege(
            CURRENT_USER,
            TABLE_NAME,
            "REFERENCES",
        ),
        func.has_table_privilege(
            CURRENT_USER,
            TABLE_NAME,
            "DELETE",
        ),
        func.has_table_privilege(
            CURRENT_USER,
            TABLE_NAME,
            "TRUNCATE",
        ),
        func.has_table_privilege(
            CURRENT_USER,
            TABLE_NAME,
            "TRIGGER",
        ),
    ).label(
        "has_forbidden_access",
    ),
)
