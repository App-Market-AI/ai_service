\set ON_ERROR_STOP on

BEGIN;

SET LOCAL lock_timeout = '5s';

SET LOCAL ROLE ai_schema_owner;


-- ============================================================
-- Research Registry.
-- ============================================================

REVOKE DELETE, TRUNCATE, TRIGGER
ON public.ai_research_runs
FROM
    ai_maintenance,
    ai_maintenance_runtime;


REVOKE UPDATE (
    current_node,
    available_at
)
ON public.ai_research_runs
FROM
    ai_maintenance,
    ai_maintenance_runtime;


-- ============================================================
-- Tenant Capacity.
-- ============================================================

REVOKE UPDATE (
    admission_enabled,
    max_active,
    max_pending_admission,
    max_outstanding,
    weight
)
ON public.ai_tenant_capacity
FROM
    ai_maintenance,
    ai_maintenance_runtime;


-- ============================================================
-- Shard Capacity.
-- ============================================================

REVOKE UPDATE (
    max_active,
    max_pending_admission,
    max_outstanding
)
ON public.ai_capacity_shard
FROM
    ai_maintenance,
    ai_maintenance_runtime;


-- ============================================================
-- Служебная таблица атомарности.
-- ============================================================

REVOKE ALL PRIVILEGES
ON public.ai_maintenance_guard
FROM
    PUBLIC,
    ai_api,
    ai_api_runtime,
    ai_execution,
    ai_execution_runtime,
    ai_maintenance,
    ai_maintenance_runtime,
    ai_claim,
    ai_scheduler,
    ai_finalization;


COMMIT;
