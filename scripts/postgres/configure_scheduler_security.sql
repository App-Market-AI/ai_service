-- Настраивает ограниченные привилегии Scheduler.

BEGIN;

SET LOCAL lock_timeout = '5s';

-- Создание роли выполняется администратором кластера.
DO
$$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_scheduler'
    ) THEN
        CREATE ROLE ai_scheduler
            LOGIN
            INHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_scheduler'
          AND (
              NOT rolcanlogin
              OR rolsuper
              OR rolcreatedb
              OR rolcreaterole
              OR rolreplication
              OR rolbypassrls
          )
    ) THEN
        RAISE EXCEPTION
            'Unsafe Scheduler role attributes';
    END IF;

    -- Scheduler не наследует посторонние роли.
    IF EXISTS (
        SELECT 1
        FROM pg_auth_members
        WHERE member = (
            SELECT oid
            FROM pg_roles
            WHERE rolname = 'ai_scheduler'
        )
    ) THEN
        RAISE EXCEPTION
            'Unexpected Scheduler membership';
    END IF;

    -- Другие роли не должны наследовать Scheduler.
    IF EXISTS (
        SELECT 1
        FROM pg_auth_members
        WHERE roleid = (
            SELECT oid
            FROM pg_roles
            WHERE rolname = 'ai_scheduler'
        )
    ) THEN
        RAISE EXCEPTION
            'Unexpected Scheduler role member';
    END IF;
END;
$$;


SET LOCAL ROLE ai_schema_owner;


GRANT USAGE ON SCHEMA public
TO ai_scheduler;

GRANT USAGE ON TYPE public.run_status
TO ai_scheduler;


-- Сбрасываем прямые табличные привилегии Scheduler.
REVOKE ALL PRIVILEGES
ON ALL TABLES IN SCHEMA public
FROM ai_scheduler;


-- Разрешаем чтение только необходимых полей Registry.
GRANT SELECT (
    run_id,
    tenant_id,
    status,
    attempt,
    cancel_requested,
    available_at,
    created_at,
    deadline_at,
    max_total_tokens
)
ON public.ai_research_runs
TO ai_scheduler;


-- Разрешаем чтение scheduler fields tenant.
GRANT SELECT (
    tenant_id,
    shard_id,
    pending_runs,
    active_runs,
    max_active,
    weight,
    virtual_runtime
)
ON public.ai_tenant_capacity
TO ai_scheduler;


-- Разрешаем чтение scheduler fields shard.
GRANT SELECT (
    shard_id,
    pending_runs,
    active_runs,
    max_active,
    scheduler_vruntime
)
ON public.ai_capacity_shard
TO ai_scheduler;


-- Scheduler видит только потенциальную очередь.
-- Динамические условия deadline проверяются Repository.
DROP POLICY IF EXISTS ai_runs_scheduler_policy
ON public.ai_research_runs;

CREATE POLICY ai_runs_scheduler_policy
ON public.ai_research_runs
AS PERMISSIVE
FOR SELECT
TO ai_scheduler
USING (
    status = 'accepted'
);


-- Scheduler должен сравнивать tenant между собой.
DROP POLICY IF EXISTS ai_tenant_capacity_scheduler_policy
ON public.ai_tenant_capacity;

CREATE POLICY ai_tenant_capacity_scheduler_policy
ON public.ai_tenant_capacity
AS PERMISSIVE
FOR SELECT
TO ai_scheduler
USING (TRUE);


-- Проверка отсутствия доступа к содержимому запросов.
DO
$$
BEGIN
    IF has_column_privilege(
        'ai_scheduler',
        'public.ai_research_runs',
        'request',
        'SELECT'
    ) THEN
        RAISE EXCEPTION
            'Unexpected Scheduler request access';
    END IF;

    IF has_column_privilege(
        'ai_scheduler',
        'public.ai_research_runs',
        'identity_snapshot',
        'SELECT'
    ) THEN
        RAISE EXCEPTION
            'Unexpected Scheduler identity access';
    END IF;

    IF has_any_column_privilege(
        'ai_scheduler',
        'public.ai_research_runs',
        'UPDATE'
    ) THEN
        RAISE EXCEPTION
            'Unexpected Scheduler update permission';
    END IF;

    IF has_any_column_privilege(
        'ai_scheduler',
        'public.ai_run_leases',
        'SELECT'
    ) THEN
        RAISE EXCEPTION
            'Unexpected Scheduler lease access';
    END IF;

    IF has_any_column_privilege(
        'ai_scheduler',
        'public.ai_run_results',
        'SELECT'
    ) THEN
        RAISE EXCEPTION
            'Unexpected Scheduler result access';
    END IF;
END;
$$;

COMMIT;
