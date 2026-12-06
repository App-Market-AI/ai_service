-- Row-Level Security для основных таблиц AI Service.

BEGIN;

SET LOCAL lock_timeout = '5s';

SET LOCAL ROLE ai_schema_owner;


-- ============================================================
-- Research Registry
-- ============================================================

ALTER TABLE public.ai_research_runs
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE public.ai_research_runs
    FORCE ROW LEVEL SECURITY;


DROP POLICY IF EXISTS ai_runs_api_policy
    ON public.ai_research_runs;

DROP POLICY IF EXISTS ai_runs_execution_policy
    ON public.ai_research_runs;

DROP POLICY IF EXISTS ai_runs_maintenance_policy
    ON public.ai_research_runs;


-- Public API видит только исследования
-- подтверждённого пользователя и tenant.
CREATE POLICY ai_runs_api_policy
ON public.ai_research_runs
AS PERMISSIVE
FOR ALL
TO ai_api_runtime
USING (
    tenant_id = (
        SELECT ai_security.current_tenant_id()
    )
    AND user_id = (
        SELECT ai_security.current_user_id()
    )
)
WITH CHECK (
    tenant_id = (
        SELECT ai_security.current_tenant_id()
    )
    AND user_id = (
        SELECT ai_security.current_user_id()
    )
);


-- Исполнительные операции ограничены tenant context.
CREATE POLICY ai_runs_execution_policy
ON public.ai_research_runs
AS PERMISSIVE
FOR ALL
TO ai_execution_runtime
USING (
    tenant_id = (
        SELECT ai_security.current_tenant_id()
    )
)
WITH CHECK (
    tenant_id = (
        SELECT ai_security.current_tenant_id()
    )
);


-- Явно разрешённый межтенантный доступ
-- для доверенных фоновых процессов.
CREATE POLICY ai_runs_maintenance_policy
ON public.ai_research_runs
AS PERMISSIVE
FOR ALL
TO ai_maintenance_runtime
USING (TRUE)
WITH CHECK (TRUE);


-- ============================================================
-- Tenant Capacity Registry
-- ============================================================

ALTER TABLE public.ai_tenant_capacity
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE public.ai_tenant_capacity
    FORCE ROW LEVEL SECURITY;


DROP POLICY IF EXISTS ai_tenant_capacity_api_policy
    ON public.ai_tenant_capacity;

DROP POLICY IF EXISTS ai_tenant_capacity_execution_policy
    ON public.ai_tenant_capacity;

DROP POLICY IF EXISTS ai_tenant_capacity_maintenance_policy
    ON public.ai_tenant_capacity;


CREATE POLICY ai_tenant_capacity_api_policy
ON public.ai_tenant_capacity
AS PERMISSIVE
FOR ALL
TO ai_api_runtime
USING (
    tenant_id = (
        SELECT ai_security.current_tenant_id()
    )
)
WITH CHECK (
    tenant_id = (
        SELECT ai_security.current_tenant_id()
    )
);


CREATE POLICY ai_tenant_capacity_execution_policy
ON public.ai_tenant_capacity
AS PERMISSIVE
FOR ALL
TO ai_execution_runtime
USING (
    tenant_id = (
        SELECT ai_security.current_tenant_id()
    )
)
WITH CHECK (
    tenant_id = (
        SELECT ai_security.current_tenant_id()
    )
);


CREATE POLICY ai_tenant_capacity_maintenance_policy
ON public.ai_tenant_capacity
AS PERMISSIVE
FOR ALL
TO ai_maintenance_runtime
USING (TRUE)
WITH CHECK (TRUE);

COMMIT;
