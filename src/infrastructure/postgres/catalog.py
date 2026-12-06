from sqlalchemy import (
    Boolean,
    String,
    column,
    table,
)
from sqlalchemy.dialects.postgresql import OID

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
