\set ON_ERROR_STOP on

\ir create_roles.sql
\ir audit_roles.sql

\ir configure_object_permissions.sql
\ir configure_rls_context.sql
\ir configure_registry_rls.sql
\ir configure_child_rls.sql

\ir audit_roles.sql
\ir audit_rls.sql
