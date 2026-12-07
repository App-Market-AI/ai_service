from typing import Final

from sqlalchemy import (
    BigInteger,
    Boolean,
    SmallInteger,
    Text,
    column,
    table,
)
from sqlalchemy.dialects.postgresql import ARRAY

# Системный каталог PostgreSQL-ролей.
PG_ROLES: Final = table(
    "pg_roles",
    column("oid", BigInteger),
    column("rolname", Text),
    column("rolinherit", Boolean),
    column("rolcanlogin", Boolean),
    column("rolsuper", Boolean),
    column("rolcreatedb", Boolean),
    column("rolcreaterole", Boolean),
    column("rolreplication", Boolean),
    column("rolbypassrls", Boolean),
    schema="pg_catalog",
)


# Системный каталог объектов PostgreSQL.
PG_CLASS: Final = table(
    "pg_class",
    column("oid", BigInteger),
    column("relname", Text),
    column("relnamespace", BigInteger),
    column("relowner", BigInteger),
    column("relkind", Text),
    column("relrowsecurity", Boolean),
    column("relforcerowsecurity", Boolean),
    schema="pg_catalog",
)


# Системный каталог схем PostgreSQL.
PG_NAMESPACE: Final = table(
    "pg_namespace",
    column("oid", BigInteger),
    column("nspname", Text),
    schema="pg_catalog",
)


# Системный каталог колонок PostgreSQL.
PG_ATTRIBUTE: Final = table(
    "pg_attribute",
    column("attrelid", BigInteger),
    column("attname", Text),
    column("attnum", SmallInteger),
    column("attisdropped", Boolean),
    schema="pg_catalog",
)


# Представление политик Row Level Security.
PG_POLICIES: Final = table(
    "pg_policies",
    column("schemaname", Text),
    column("tablename", Text),
    column("policyname", Text),
    column("permissive", Text),
    column("roles", ARRAY(Text)),
    column("cmd", Text),
    column("qual", Text),
    column("with_check", Text),
    schema="pg_catalog",
)


# Системный каталог PostgreSQL-триггеров.
PG_TRIGGER: Final = table(
    "pg_trigger",
    column("oid", BigInteger),
    column("tgrelid", BigInteger),
    column("tgname", Text),
    column("tgfoid", BigInteger),
    column("tgenabled", Text),
    column("tgisinternal", Boolean),
    column("tgdeferrable", Boolean),
    column("tginitdeferred", Boolean),
    schema="pg_catalog",
)


# Системный каталог PostgreSQL-функций.
PG_PROC: Final = table(
    "pg_proc",
    column("oid", BigInteger),
    column("proname", Text),
    column("pronamespace", BigInteger),
    column("proowner", BigInteger),
    column("prosecdef", Boolean),
    schema="pg_catalog",
)


# Системный каталог membership PostgreSQL-ролей.
PG_AUTH_MEMBERS: Final = table(
    "pg_auth_members",
    column("roleid", BigInteger),
    column("member", BigInteger),
    column("grantor", BigInteger),
    column("admin_option", Boolean),
    schema="pg_catalog",
)
