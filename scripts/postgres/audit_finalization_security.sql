\set ON_ERROR_STOP on

BEGIN;

-- Проверяем наличие таблиц и состояние RLS.
SELECT
    namespace.nspname AS schema_name,
    relation.relname AS table_name,
    pg_get_userbyid(relation.relowner) AS owner,
    relation.relrowsecurity AS rls_enabled,
    relation.relforcerowsecurity AS rls_forced
FROM pg_catalog.pg_class AS relation

JOIN pg_catalog.pg_namespace AS namespace
    ON namespace.oid = relation.relnamespace

WHERE namespace.nspname = 'public'
  AND relation.relname IN (
      'ai_execution_commands',
      'ai_capacity_shard',
      'ai_tenant_capacity',
      'ai_research_runs',
      'ai_run_leases',
      'ai_run_results',
      'ai_run_events',
      'ai_llm_operations'
  )

ORDER BY relation.relname;


-- Проверяем существующие runtime-роли.
SELECT
    rolname,
    rolcanlogin,
    rolinherit,
    rolsuper,
    rolcreatedb,
    rolcreaterole,
    rolreplication,
    rolbypassrls
FROM pg_catalog.pg_roles

WHERE rolname IN (
    'ai_api',
    'ai_claim',
    'ai_execution',
    'ai_maintenance',
    'ai_finalization'
)

ORDER BY rolname;


-- Проверяем существующие политики доступа.
SELECT
    tablename,
    policyname,
    permissive,
    roles,
    cmd,
    qual,
    with_check
FROM pg_catalog.pg_policies

WHERE schemaname = 'public'
  AND tablename IN (
      'ai_execution_commands',
      'ai_capacity_shard',
      'ai_tenant_capacity',
      'ai_research_runs',
      'ai_run_leases',
      'ai_run_results',
      'ai_run_events',
      'ai_llm_operations'
  )

ORDER BY
    tablename,
    policyname;

ROLLBACK;
