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

DO
$$
BEGIN
    -- Не допускаем посторонние разрешающие политики.
    IF EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'ai_research_runs'
          AND policyname NOT IN (
              'ai_runs_api_policy',
              'ai_runs_execution_policy',
              'ai_runs_maintenance_policy',
              'ai_runs_scheduler_policy',
              'ai_runs_claim_policy',
              'ai_runs_claim_update_policy',
              'ai_runs_finalization_select_policy',
              'ai_runs_finalization_update_policy'
          )
    ) THEN
        RAISE EXCEPTION
            'Unexpected research registry RLS policy';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'ai_tenant_capacity'
          AND policyname NOT IN (
              'ai_tenant_capacity_api_policy',
              'ai_tenant_capacity_execution_policy',
              'ai_tenant_capacity_maintenance_policy',
              'ai_tenant_capacity_scheduler_policy',
              'ai_tenant_capacity_claim_policy',
              'ai_tenant_capacity_finalization_policy'
          )
    ) THEN
        RAISE EXCEPTION
            'Unexpected tenant capacity RLS policy';
    END IF;
END;
$$;

COMMIT;
