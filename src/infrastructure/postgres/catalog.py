from sqlalchemy import (
    Boolean,
    String,
    column,
    table,
)
from sqlalchemy.dialects.postgresql import CHAR, OID

PG_ROLES = table(
    "pg_roles",
    column("oid", OID),
    column("rolname", String),
    column("rolsuper", Boolean),
    column("rolcreatedb", Boolean),
    column("rolcreaterole", Boolean),
    column("rolreplication", Boolean),
    column("rolbypassrls", Boolean),
    schema="pg_catalog",
)


PG_CLASS = table(
    "pg_class",
    column("oid", OID),
    column("relname", String),
    column("relnamespace", OID),
    column("relowner", OID),
    column("relkind", String),
    column("relrowsecurity", Boolean),
    column("relforcerowsecurity", Boolean),
    schema="pg_catalog",
)


PG_NAMESPACE = table(
    "pg_namespace",
    column("oid", OID),
    column("nspname", String),
    column("nspowner", OID),
    schema="pg_catalog",
)


PG_AUTH_MEMBERS = table(
    "pg_auth_members",
    column("roleid", OID),
    column("member", OID),
    schema="pg_catalog",
)


PG_DATABASE = table(
    "pg_database",
    column("oid", OID),
    column("datname", String),
    column("datdba", OID),
    schema="pg_catalog",
)

PG_TRIGGER = table(
    "pg_trigger",
    column("oid", OID()),
    column("tgrelid", OID()),
    column("tgfoid", OID()),
    column("tgname", String()),
    column("tgenabled", CHAR(1)),
    column("tgisinternal", Boolean()),
    column("tgdeferrable", Boolean()),
    column("tginitdeferred", Boolean()),
    schema="pg_catalog",
)


PG_PROC = table(
    "pg_proc",
    column("oid", OID()),
    column("proname", String()),
    column("pronamespace", OID()),
    column("proowner", OID()),
    column("prosecdef", Boolean()),
    schema="pg_catalog",
)
