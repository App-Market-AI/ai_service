-- Настройка безопасности дочерних таблиц Research Registry.
--
-- Предварительные требования:
-- 1. Созданы PostgreSQL Roles.
-- 2. Настроены владельцы объектов.
-- 3. Включён RLS для ai_research_runs.
--
-- На текущем этапе выполняется только в тестовой БД.

BEGIN;

SET LOCAL lock_timeout = '5s';

SET LOCAL ROLE ai_schema_owner;


-- ============================================================
-- Сброс существующих разрешений и настройка RLS.
-- ============================================================

DO
$$
DECLARE
    _table_name TEXT;
BEGIN
    FOREACH _table_name IN ARRAY ARRAY[
        'ai_run_leases',
        'ai_run_events',
        'ai_run_results',
        'ai_run_metrics',
        'ai_run_evidence',
        'ai_run_checkpoints',
        'ai_llm_operations'
    ]
    LOOP
        -- Сбрасываем существующие табличные разрешения.
        EXECUTE format(
            'REVOKE ALL PRIVILEGES ON TABLE public.%I
             FROM PUBLIC,
                  ai_migrator,
                  ai_api,
                  ai_execution,
                  ai_maintenance,
                  ai_api_runtime,
                  ai_execution_runtime,
                  ai_maintenance_runtime',
            _table_name
        );

        -- Включаем обязательную защиту строк.
        EXECUTE format(
            'ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',
            _table_name
        );

        EXECUTE format(
            'ALTER TABLE public.%I FORCE ROW LEVEL SECURITY',
            _table_name
        );

        -- Удаляем ранее созданные политики.
        EXECUTE format(
            'DROP POLICY IF EXISTS child_api_policy
             ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS child_execution_policy
             ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS child_maintenance_policy
             ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS ai_reclaim_checkpoint_guard ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS ai_reclaim_llm_guard ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS ai_reclaim_owner_lease_read ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS ai_claim_lease_read_policy ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS ai_claim_lease_insert_policy ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS ai_claim_lease_update_policy ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS ai_claim_event_insert_policy ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS
                ai_finalization_lease_select_policy
             ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS
                ai_finalization_lease_lock_policy
             ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS
                ai_finalization_lease_delete_policy
             ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS
                ai_finalization_result_insert_policy
             ON public.%I',
            _table_name
        );

        EXECUTE format(
            'DROP POLICY IF EXISTS
                ai_finalization_event_insert_policy
             ON public.%I',
            _table_name
        );

        -- Не допускаем неожиданного объединения
        -- с посторонними разрешающими политиками.
        IF EXISTS (
            SELECT 1
            FROM pg_policies
            WHERE schemaname = 'public'
              AND tablename = _table_name
        ) THEN
            RAISE EXCEPTION
                'Unexpected RLS policy on table %',
                _table_name;
        END IF;

        -- Public API наследует tenant и user isolation
        -- родительского ResearchRun.
        IF _table_name NOT IN (
            'ai_run_checkpoints',
            'ai_llm_operations'
        ) THEN
            EXECUTE format(
                'CREATE POLICY child_api_policy
                 ON public.%1$I
                 AS PERMISSIVE
                 FOR ALL
                 TO ai_api_runtime
                 USING (
                     EXISTS (
                         SELECT 1
                         FROM public.ai_research_runs AS run
                         WHERE run.run_id = %1$I.run_id
                     )
                 )
                 WITH CHECK (
                     EXISTS (
                         SELECT 1
                         FROM public.ai_research_runs AS run
                         WHERE run.run_id = %1$I.run_id
                     )
                 )',
                _table_name
            );
        END IF;

        -- Execution наследует tenant isolation
        -- родительского ResearchRun.
        EXECUTE format(
            'CREATE POLICY child_execution_policy
             ON public.%1$I
             AS PERMISSIVE
             FOR ALL
             TO ai_execution_runtime
             USING (
                 EXISTS (
                     SELECT 1
                     FROM public.ai_research_runs AS run
                     WHERE run.run_id = %1$I.run_id
                 )
             )
             WITH CHECK (
                 EXISTS (
                     SELECT 1
                     FROM public.ai_research_runs AS run
                     WHERE run.run_id = %1$I.run_id
                 )
             )',
            _table_name
        );

        -- Maintenance наследует разрешённую
        -- межтенантную видимость Research Registry.
        EXECUTE format(
            'CREATE POLICY child_maintenance_policy
             ON public.%1$I
             AS PERMISSIVE
             FOR ALL
             TO ai_maintenance_runtime
             USING (
                 EXISTS (
                     SELECT 1
                     FROM public.ai_research_runs AS run
                     WHERE run.run_id = %1$I.run_id
                 )
             )
             WITH CHECK (
                 EXISTS (
                     SELECT 1
                     FROM public.ai_research_runs AS run
                     WHERE run.run_id = %1$I.run_id
                 )
             )',
            _table_name
        );
    END LOOP;
END;
$$;


-- ============================================================
-- Public API
-- ============================================================

GRANT SELECT ON TABLE
    public.ai_run_leases,
    public.ai_run_events,
    public.ai_run_results,
    public.ai_run_metrics,
    public.ai_run_evidence
TO ai_api_runtime;

-- StartResearch и Cancellation создают события.
GRANT INSERT ON public.ai_run_events
TO ai_api_runtime;

-- Отмена ожидающего исследования требует сохранения результата.
GRANT INSERT ON public.ai_run_results
TO ai_api_runtime;


-- ============================================================
-- Execution Control Plane
-- ============================================================

GRANT SELECT, INSERT ON TABLE
    public.ai_run_leases,
    public.ai_run_events,
    public.ai_run_results,
    public.ai_run_metrics,
    public.ai_run_evidence,
    public.ai_run_checkpoints,
    public.ai_llm_operations
TO ai_execution_runtime;


-- Worker может продлевать существующую Lease,
-- но не может напрямую изменить поколение владения.
GRANT UPDATE (
    lease_until,
    heartbeat_at
)
ON public.ai_run_leases
TO ai_execution_runtime;

GRANT DELETE ON public.ai_run_leases
TO ai_execution_runtime;


-- Обновление состояния существующего checkpoint.
GRANT UPDATE (
    state
)
ON public.ai_run_checkpoints
TO ai_execution_runtime;


-- Обновление состояния LLM-операции.
GRANT UPDATE (
    status,
    cost_usd,
    tokens_in,
    tokens_out,
    response,
    updated_at
)
ON public.ai_llm_operations
TO ai_execution_runtime;


-- ============================================================
-- Maintenance
-- ============================================================

GRANT SELECT ON TABLE
    public.ai_run_leases,
    public.ai_run_events,
    public.ai_run_results,
    public.ai_run_metrics,
    public.ai_run_evidence,
    public.ai_run_checkpoints,
    public.ai_llm_operations
TO ai_maintenance_runtime;

-- Sweeper удаляет Lease при Recovery или Finalization.
GRANT DELETE ON public.ai_run_leases
TO ai_maintenance_runtime;

-- Sweeper сохраняет события переходов состояния.
GRANT INSERT ON public.ai_run_events
TO ai_maintenance_runtime;

-- Sweeper сохраняет терминальный результат.
GRANT INSERT ON public.ai_run_results
TO ai_maintenance_runtime;

COMMIT;
