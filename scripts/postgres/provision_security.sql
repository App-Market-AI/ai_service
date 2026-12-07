\set ON_ERROR_STOP on

\ir create_roles.sql
\ir audit_roles.sql

\ir configure_object_permissions.sql
\ir configure_rls_context.sql
\ir configure_registry_rls.sql
\ir configure_child_rls.sql

\ir configure_scheduler_security.sql
\ir configure_claim_security.sql

\ir configure_finalization_security.sql
\ir configure_finalization_atomicity.sql

\ir configure_maintenance_security.sql
\ir configure_maintenance_atomicity.sql
\ir configure_maintenance_permissions.sql

\ir audit_roles.sql
\ir audit_rls.sql
\ir audit_finalization_security.sql
\ir audit_maintenance_security.sql
