-- Настройка владельцев объектов и минимальных
-- привилегий PostgreSQL для AI Service.
--
-- Выполняется администратором в выделенной БД AI Service.
-- На текущем этапе используется только в тестовой БД.

BEGIN;

SET LOCAL lock_timeout = '5s';

-- Запрещаем создание объектов произвольными пользователями.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- Назначаем владельца схемы.
ALTER SCHEMA public OWNER TO ai_schema_owner;

-- Передаём владение таблицами AI Service.
ALTER TABLE public.ai_research_runs
    OWNER TO ai_schema_owner;

ALTER TABLE public.ai_run_leases
    OWNER TO ai_schema_owner;

ALTER TABLE public.ai_run_events
    OWNER TO ai_schema_owner;

ALTER TABLE public.ai_run_results
    OWNER TO ai_schema_owner;

ALTER TABLE public.ai_run_metrics
    OWNER TO ai_schema_owner;

ALTER TABLE public.ai_run_evidence
    OWNER TO ai_schema_owner;

ALTER TABLE public.ai_run_checkpoints
    OWNER TO ai_schema_owner;

ALTER TABLE public.ai_llm_operations
    OWNER TO ai_schema_owner;

ALTER TABLE public.ai_tenant_capacity
    OWNER TO ai_schema_owner;

ALTER TABLE public.ai_capacity_shard
    OWNER TO ai_schema_owner;

ALTER TABLE public.ai_capacity_topology
    OWNER TO ai_schema_owner;

ALTER TABLE public.alembic_version
    OWNER TO ai_schema_owner;

    -- Настраиваем владельца реестра Execution Commands.
    -- Проверка существования необходима для совместимости
    -- с историческими миграциями.
    DO
    $$
    BEGIN
        IF to_regclass(
            'public.ai_execution_commands'
        ) IS NOT NULL THEN

            ALTER TABLE public.ai_execution_commands
                OWNER TO ai_schema_owner;

            REVOKE ALL PRIVILEGES
            ON TABLE public.ai_execution_commands
            FROM
                PUBLIC,
                ai_migrator,
                ai_api,
                ai_execution,
                ai_maintenance,
                ai_api_runtime,
                ai_execution_runtime,
                ai_maintenance_runtime;

        END IF;
    END;
    $$;

-- PostgreSQL enum из первой миграции проекта.
ALTER TYPE public.run_status
    OWNER TO ai_schema_owner;

-- Удаляем прямые табличные разрешения.
REVOKE ALL PRIVILEGES ON TABLE
    public.ai_research_runs,
    public.ai_run_leases,
    public.ai_run_events,
    public.ai_run_results,
    public.ai_run_metrics,
    public.ai_run_evidence,
    public.ai_run_checkpoints,
    public.ai_llm_operations,
    public.ai_tenant_capacity,
    public.ai_capacity_shard,
    public.ai_capacity_topology,
    public.alembic_version
FROM
    PUBLIC,
    ai_migrator,
    ai_api,
    ai_execution,
    ai_maintenance,
    ai_api_runtime,
    ai_execution_runtime,
    ai_maintenance_runtime;

-- Доступ к схеме.
GRANT USAGE ON SCHEMA public TO
    ai_migrator,
    ai_api_runtime,
    ai_execution_runtime,
    ai_maintenance_runtime;

REVOKE ALL PRIVILEGES ON TYPE public.run_status
FROM PUBLIC;

GRANT USAGE ON TYPE public.run_status TO
    ai_api_runtime,
    ai_execution_runtime,
    ai_maintenance_runtime;


-- ============================================================
-- Public API
-- ============================================================

GRANT SELECT, INSERT
ON public.ai_research_runs
TO ai_api_runtime;

-- API может изменять только поля, необходимые для отмены
-- и соответствующего терминального перехода.
GRANT UPDATE (
    status,
    cancel_requested,
    cancel_requested_at,
    finished_at,
    expires_at,
    event_seq
)
ON public.ai_research_runs
TO ai_api_runtime;

GRANT SELECT, INSERT
ON public.ai_tenant_capacity
TO ai_api_runtime;

GRANT UPDATE (
    pending_runs,
    active_runs
)
ON public.ai_tenant_capacity
TO ai_api_runtime;

GRANT SELECT
ON public.ai_capacity_shard
TO ai_api_runtime;

GRANT UPDATE (
    pending_runs,
    active_runs
)
ON public.ai_capacity_shard
TO ai_api_runtime;

GRANT SELECT
ON public.ai_capacity_topology
TO ai_api_runtime;


-- ============================================================
-- Execution Control Plane
-- ============================================================

GRANT SELECT
ON public.ai_research_runs
TO ai_execution_runtime;

GRANT UPDATE (
    status,
    result_kind,
    error_code,
    current_node,
    event_seq,
    attempt,
    fence,
    budget_reserved_usd,
    budget_spent_usd,
    budget_unknown_usd,
    tokens_in,
    tokens_out,
    tokens_reserved,
    tokens_unknown,
    llm_calls,
    llm_calls_reserved,
    llm_calls_unknown,
    tool_calls,
    budget_overrun,
    usage_estimated,
    usage_version,
    available_at,
    started_at,
    finished_at,
    expires_at
)
ON public.ai_research_runs
TO ai_execution_runtime;

GRANT SELECT
ON public.ai_tenant_capacity
TO ai_execution_runtime;

GRANT UPDATE (
    pending_runs,
    active_runs,
    virtual_runtime
)
ON public.ai_tenant_capacity
TO ai_execution_runtime;

GRANT SELECT
ON public.ai_capacity_shard
TO ai_execution_runtime;

GRANT UPDATE (
    pending_runs,
    active_runs
)
ON public.ai_capacity_shard
TO ai_execution_runtime;

GRANT SELECT
ON public.ai_capacity_topology
TO ai_execution_runtime;


-- ============================================================
-- Maintenance
-- ============================================================

GRANT SELECT, DELETE
ON public.ai_research_runs
TO ai_maintenance_runtime;

GRANT UPDATE (
    status,
    result_kind,
    error_code,
    event_seq,
    current_node,
    available_at,
    finished_at,
    expires_at
)
ON public.ai_research_runs
TO ai_maintenance_runtime;

GRANT SELECT
ON public.ai_tenant_capacity
TO ai_maintenance_runtime;

GRANT UPDATE (
    pending_runs,
    active_runs,
    admission_enabled,
    max_active,
    max_pending_admission,
    max_outstanding,
    weight
)
ON public.ai_tenant_capacity
TO ai_maintenance_runtime;

GRANT SELECT
ON public.ai_capacity_shard
TO ai_maintenance_runtime;

GRANT UPDATE (
    pending_runs,
    active_runs,
    max_active,
    max_pending_admission,
    max_outstanding
)
ON public.ai_capacity_shard
TO ai_maintenance_runtime;

GRANT SELECT
ON public.ai_capacity_topology
TO ai_maintenance_runtime;

COMMIT;
