BEGIN;

SET LOCAL lock_timeout = '5s';

DO
$$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_claim'
    ) THEN
        CREATE ROLE ai_claim
            LOGIN
            NOINHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_claim'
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
            'Unsafe Claim role attributes';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_auth_members
        WHERE member = (
            SELECT oid
            FROM pg_roles
            WHERE rolname = 'ai_claim'
        )
        OR roleid = (
            SELECT oid
            FROM pg_roles
            WHERE rolname = 'ai_claim'
        )
    ) THEN
        RAISE EXCEPTION
            'Unexpected Claim role membership';
    END IF;
END;
$$;

-- Проверяем, что общий этап Object Permissions
-- корректно подготовил таблицу Execution Commands.
DO
$$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_class AS relation
        JOIN pg_catalog.pg_namespace AS namespace
            ON namespace.oid = relation.relnamespace
        WHERE namespace.nspname = 'public'
          AND relation.relname = 'ai_execution_commands'
          AND relation.relkind = 'r'
          AND pg_get_userbyid(relation.relowner)
              = 'ai_schema_owner'
    ) THEN
        RAISE EXCEPTION
            'Invalid Execution Commands table ownership';
    END IF;
END;
$$;

SET LOCAL ROLE ai_schema_owner;

GRANT USAGE ON SCHEMA public TO ai_claim;

GRANT USAGE ON TYPE public.run_status TO ai_claim;

REVOKE ALL PRIVILEGES
ON public.ai_execution_commands
FROM PUBLIC,
     ai_api,
     ai_execution,
     ai_scheduler,
     ai_maintenance;

-- =====================================================
-- Research Registry
-- =====================================================

GRANT SELECT (
    run_id,
    tenant_id,
    user_id,
    status,
    attempt,
    fence,
    event_seq,
    cancel_requested,
    available_at,
    created_at,
    started_at,
    deadline_at,
    max_total_tokens,
    request,
    identity_snapshot,
    effective_limits,
    payload_schema_version,
    state_schema_version,
    graph_version,
    model_policy_version,
    budget_spent_usd,
    budget_reserved_usd,
    budget_unknown_usd,
    tokens_in,
    tokens_out,
    tokens_reserved,
    tokens_unknown,
    llm_calls,
    llm_calls_reserved,
    llm_calls_unknown,
    tool_calls
)
ON public.ai_research_runs
TO ai_claim;

GRANT SELECT (
    heartbeat_at
)
ON public.ai_run_leases
TO ai_claim;

GRANT UPDATE (
    worker_id,
    fence,
    heartbeat_at,
    lease_until
)
ON public.ai_run_leases
TO ai_claim;

GRANT UPDATE (
    status,
    attempt,
    fence,
    started_at,
    event_seq
)
ON public.ai_research_runs
TO ai_claim;

DROP POLICY IF EXISTS ai_runs_claim_policy
ON public.ai_research_runs;

CREATE POLICY ai_runs_claim_policy
ON public.ai_research_runs
FOR SELECT
TO ai_claim
USING (
    status IN ('accepted', 'running')
);

DROP POLICY IF EXISTS ai_runs_claim_update_policy
ON public.ai_research_runs;

CREATE POLICY ai_runs_claim_update_policy
ON public.ai_research_runs
FOR UPDATE
TO ai_claim
USING (
    status IN ('accepted', 'running')
)
WITH CHECK (
    status = 'running'
);

-- =====================================================
-- Tenant Capacity
-- =====================================================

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
TO ai_claim;

GRANT UPDATE (
    pending_runs,
    active_runs,
    virtual_runtime
)
ON public.ai_tenant_capacity
TO ai_claim;

DROP POLICY IF EXISTS ai_tenant_capacity_claim_policy
ON public.ai_tenant_capacity;

CREATE POLICY ai_tenant_capacity_claim_policy
ON public.ai_tenant_capacity
FOR ALL
TO ai_claim
USING (TRUE)
WITH CHECK (TRUE);

-- =====================================================
-- Shard Capacity
-- =====================================================

GRANT SELECT (
    shard_id,
    pending_runs,
    active_runs,
    max_active,
    scheduler_vruntime
)
ON public.ai_capacity_shard
TO ai_claim;

GRANT UPDATE (
    pending_runs,
    active_runs,
    scheduler_vruntime
)
ON public.ai_capacity_shard
TO ai_claim;

-- =====================================================
-- Worker Lease
-- =====================================================

GRANT SELECT (
    run_id,
    worker_id,
    fence,
    lease_until
)
ON public.ai_run_leases
TO ai_claim;

GRANT INSERT (
    run_id,
    worker_id,
    fence,
    heartbeat_at,
    lease_until
)
ON public.ai_run_leases
TO ai_claim;

DROP POLICY IF EXISTS ai_claim_lease_read_policy
ON public.ai_run_leases;

CREATE POLICY ai_claim_lease_read_policy
ON public.ai_run_leases
FOR SELECT
TO ai_claim
USING (
    worker_id = NULLIF(
        current_setting('app.worker_id', true),
        ''
    )
    OR lease_until <= clock_timestamp()
);

DROP POLICY IF EXISTS ai_claim_lease_update_policy
ON public.ai_run_leases;

CREATE POLICY ai_claim_lease_update_policy
ON public.ai_run_leases
FOR UPDATE
TO ai_claim
USING (
    lease_until <= clock_timestamp()
)
WITH CHECK (
    worker_id = NULLIF(
        current_setting('app.worker_id', true),
        ''
    )
    AND EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run
        WHERE run.run_id = ai_run_leases.run_id
          AND run.status = 'running'
          AND run.fence = ai_run_leases.fence
          AND NOT run.cancel_requested
          AND ai_run_leases.lease_until <= run.deadline_at
    )
);

DROP POLICY IF EXISTS ai_reclaim_owner_run_read
ON public.ai_research_runs;

CREATE POLICY ai_reclaim_owner_run_read
ON public.ai_research_runs
FOR SELECT
TO ai_schema_owner
USING (
    session_user = 'ai_claim'
    AND status = 'running'
);


DROP POLICY IF EXISTS ai_reclaim_owner_lease_read
ON public.ai_run_leases;

CREATE POLICY ai_reclaim_owner_lease_read
ON public.ai_run_leases
FOR SELECT
TO ai_schema_owner
USING (
    session_user = 'ai_claim'
    AND lease_until <= clock_timestamp()
);


DROP POLICY IF EXISTS ai_reclaim_checkpoint_guard
ON public.ai_run_checkpoints;

CREATE POLICY ai_reclaim_checkpoint_guard
ON public.ai_run_checkpoints
FOR SELECT
TO ai_schema_owner
USING (
    session_user = 'ai_claim'
);


DROP POLICY IF EXISTS ai_reclaim_llm_guard
ON public.ai_llm_operations;

CREATE POLICY ai_reclaim_llm_guard
ON public.ai_llm_operations
FOR SELECT
TO ai_schema_owner
USING (
    session_user = 'ai_claim'
);

DROP POLICY IF EXISTS ai_claim_lease_insert_policy
ON public.ai_run_leases;

CREATE POLICY ai_claim_lease_insert_policy
ON public.ai_run_leases
FOR INSERT
TO ai_claim
WITH CHECK (
    worker_id =
        NULLIF(
            current_setting('app.worker_id', true),
            ''
        )
    AND EXISTS (
        SELECT 1

        FROM public.ai_research_runs AS run

        WHERE run.run_id = ai_run_leases.run_id

          AND run.status = 'running'

          AND run.fence = ai_run_leases.fence

          AND ai_run_leases.lease_until
                <= run.deadline_at
    )
);

-- =====================================================
-- Research Events
-- =====================================================

GRANT INSERT (
    run_id,
    seq,
    type,
    payload,
    created_at
)
ON public.ai_run_events
TO ai_claim;

DROP POLICY IF EXISTS ai_claim_event_insert_policy
ON public.ai_run_events;

CREATE POLICY ai_claim_event_insert_policy
ON public.ai_run_events
FOR INSERT
TO ai_claim
WITH CHECK (
    type IN (
        'run_started',
        'run_reclaimed'
    )
    AND EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run

        JOIN public.ai_run_leases AS lease
            ON lease.run_id = run.run_id

        WHERE run.run_id = ai_run_events.run_id

          AND run.status = 'running'

          AND run.event_seq = ai_run_events.seq

          AND lease.fence = run.fence

          AND lease.worker_id = NULLIF(
              current_setting('app.worker_id', true),
              ''
          )
    )
);

-- =====================================================
-- Durable Command Receipts
-- =====================================================

ALTER TABLE public.ai_execution_commands
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE public.ai_execution_commands
    FORCE ROW LEVEL SECURITY;

GRANT SELECT, INSERT
ON public.ai_execution_commands
TO ai_claim;

GRANT UPDATE (
    response,
    completed_at
)
ON public.ai_execution_commands
TO ai_claim;

DROP POLICY IF EXISTS ai_claim_commands_policy
ON public.ai_execution_commands;

CREATE POLICY ai_claim_commands_policy
ON public.ai_execution_commands
FOR ALL
TO ai_claim
USING (
    command_type = 'claim_research'

    AND caller_id =
        NULLIF(
            current_setting('app.worker_id', true),
            ''
        )
)
WITH CHECK (
    command_type = 'claim_research'

    AND caller_id =
        NULLIF(
            current_setting('app.worker_id', true),
            ''
        )
);

-- =====================================================
-- Reclaim Recovery Safety
-- =====================================================

-- Разрешаем владельцу схемы выполнять ограниченную
-- проверку наличия сохранённого состояния.

DROP POLICY IF EXISTS ai_reclaim_checkpoint_guard
ON public.ai_run_checkpoints;

CREATE POLICY ai_reclaim_checkpoint_guard
ON public.ai_run_checkpoints
FOR SELECT
TO ai_schema_owner
USING (TRUE);

DROP POLICY IF EXISTS ai_reclaim_llm_guard
ON public.ai_llm_operations;

CREATE POLICY ai_reclaim_llm_guard
ON public.ai_llm_operations
FOR SELECT
TO ai_schema_owner
USING (TRUE);


CREATE OR REPLACE FUNCTION public.ai_reclaim_has_recovery_state(
    _run_id UUID
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF session_user <> 'ai_claim' THEN
        RAISE EXCEPTION
            'Invalid reclaim database identity'
            USING ERRCODE = '42501';
    END IF;

    IF NULLIF(
        current_setting('app.worker_id', true),
        ''
    ) IS NULL THEN
        RAISE EXCEPTION
            'Missing worker context'
            USING ERRCODE = '42501';
    END IF;

    -- Недопустимый кандидат всегда считается
    -- небезопасным для восстановления.
    IF NOT EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run

        JOIN public.ai_run_leases AS lease
            ON lease.run_id = run.run_id

        WHERE run.run_id = _run_id

          AND run.status = 'running'

          AND run.fence = lease.fence

          AND NOT run.cancel_requested

          AND run.deadline_at > clock_timestamp()

          AND lease.lease_until <= clock_timestamp()
    ) THEN
        RETURN TRUE;
    END IF;

    RETURN
        EXISTS (
            SELECT 1
            FROM public.ai_llm_operations
            WHERE run_id = _run_id
        )
        OR EXISTS (
            SELECT 1
            FROM public.ai_run_checkpoints
            WHERE run_id = _run_id
        );
END;
$$;


REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_reclaim_has_recovery_state(UUID)
FROM PUBLIC;

GRANT EXECUTE
ON FUNCTION public.ai_reclaim_has_recovery_state(UUID)
TO ai_claim;

CREATE OR REPLACE FUNCTION public.ai_guard_claim_run_transition()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS
$$
DECLARE
    _now TIMESTAMPTZ := clock_timestamp();
BEGIN
    -- Остальные runtime-роли продолжают использовать
    -- собственные правила изменения ResearchRun.
    IF current_user <> 'ai_claim' THEN
        RETURN NEW;
    END IF;

    IF NULLIF(
        current_setting('app.worker_id', true),
        ''
    ) IS NULL THEN
        RAISE EXCEPTION
            'Missing worker context'
            USING ERRCODE = '42501';
    END IF;

    -- Сохраняем существующий сценарий обычного Claim.
    IF OLD.status = 'accepted'
       AND NEW.status = 'running'
    THEN
        RETURN NEW;
    END IF;

    -- Все остальные операции должны быть Reclaim.
    IF OLD.status <> 'running'
       OR NEW.status <> 'running'
    THEN
        RAISE EXCEPTION
            'Invalid reclaim status transition'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.cancel_requested THEN
        RAISE EXCEPTION
            'Cancelled research cannot be reclaimed'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.deadline_at <= _now THEN
        RAISE EXCEPTION
            'Expired research deadline'
            USING ERRCODE = '42501';
    END IF;

    -- Жёсткий предел количества поколений выполнения.
    IF OLD.attempt >= 3 THEN
        RAISE EXCEPTION
            'Maximum research attempts exceeded'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.attempt <> OLD.attempt + 1
       OR NEW.fence <> OLD.fence + 1
       OR NEW.event_seq <> OLD.event_seq + 1
    THEN
        RAISE EXCEPTION
            'Invalid reclaim generation transition'
            USING ERRCODE = '42501';
    END IF;

    -- Reclaim не должен изменять другие поля Run.
    IF (
        to_jsonb(NEW) - ARRAY[
            'attempt',
            'fence',
            'event_seq'
        ]
    ) IS DISTINCT FROM (
        to_jsonb(OLD) - ARRAY[
            'attempt',
            'fence',
            'event_seq'
        ]
    ) THEN
        RAISE EXCEPTION
            'Unexpected reclaim research mutation'
            USING ERRCODE = '42501';
    END IF;

    -- Проверяем, что текущее владение действительно истекло.
    IF NOT EXISTS (
        SELECT 1
        FROM public.ai_run_leases AS lease
        WHERE lease.run_id = OLD.run_id
          AND lease.fence = OLD.fence
          AND lease.lease_until <= _now
    ) THEN
        RAISE EXCEPTION
            'Active or missing worker lease'
            USING ERRCODE = '42501';
    END IF;

    -- Не разрешаем повторное выполнение платных операций.
    IF OLD.budget_spent_usd <> 0
       OR OLD.budget_reserved_usd <> 0
       OR OLD.budget_unknown_usd <> 0
       OR OLD.tokens_in <> 0
       OR OLD.tokens_out <> 0
       OR OLD.tokens_reserved <> 0
       OR OLD.tokens_unknown <> 0
       OR OLD.llm_calls <> 0
       OR OLD.llm_calls_reserved <> 0
       OR OLD.llm_calls_unknown <> 0
       OR OLD.tool_calls <> 0
    THEN
        RAISE EXCEPTION
            'Research contains resource usage'
            USING ERRCODE = '42501';
    END IF;

    IF public.ai_reclaim_has_recovery_state(
        OLD.run_id
    ) THEN
        RAISE EXCEPTION
            'Unsafe reclaim recovery state'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;


REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_guard_claim_run_transition()
FROM PUBLIC;


DROP TRIGGER IF EXISTS ai_guard_claim_run_transition
ON public.ai_research_runs;

CREATE TRIGGER ai_guard_claim_run_transition
BEFORE UPDATE
ON public.ai_research_runs
FOR EACH ROW
EXECUTE FUNCTION public.ai_guard_claim_run_transition();

CREATE OR REPLACE FUNCTION public.ai_guard_claim_lease_transition()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS
$$
DECLARE
    _now TIMESTAMPTZ := clock_timestamp();

    _worker_id TEXT := NULLIF(
        current_setting('app.worker_id', true),
        ''
    );
BEGIN
    IF current_user <> 'ai_claim' THEN
        RETURN NEW;
    END IF;

    IF _worker_id IS NULL THEN
        RAISE EXCEPTION
            'Missing worker context'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.lease_until > _now THEN
        RAISE EXCEPTION
            'Active worker lease cannot be reclaimed'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.run_id IS DISTINCT FROM OLD.run_id THEN
        RAISE EXCEPTION
            'Worker lease run identifier cannot be changed'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.fence <> OLD.fence + 1 THEN
        RAISE EXCEPTION
            'Invalid worker lease fencing transition'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.worker_id IS DISTINCT FROM _worker_id THEN
        RAISE EXCEPTION
            'Invalid replacement worker identity'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.heartbeat_at < OLD.heartbeat_at
       OR NEW.heartbeat_at > _now
       OR NEW.lease_until <= _now
       OR NEW.heartbeat_at >= NEW.lease_until
    THEN
        RAISE EXCEPTION
            'Invalid reclaimed worker lease timestamps'
            USING ERRCODE = '42501';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run

        WHERE run.run_id = NEW.run_id

          AND run.status = 'running'

          AND run.fence = NEW.fence

          AND NOT run.cancel_requested

          AND run.deadline_at > _now

          AND NEW.lease_until <= run.deadline_at
    ) THEN
        RAISE EXCEPTION
            'Invalid reclaimed worker lease ownership'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;


REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_guard_claim_lease_transition()
FROM PUBLIC;


DROP TRIGGER IF EXISTS ai_guard_claim_lease_transition
ON public.ai_run_leases;

CREATE TRIGGER ai_guard_claim_lease_transition
BEFORE UPDATE
ON public.ai_run_leases
FOR EACH ROW
EXECUTE FUNCTION public.ai_guard_claim_lease_transition();

CREATE OR REPLACE FUNCTION public.ai_validate_reclaimed_ownership()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF current_user <> 'ai_claim' THEN
        RETURN NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run

        JOIN public.ai_run_leases AS lease
            ON lease.run_id = run.run_id

        WHERE run.run_id = NEW.run_id

          AND run.status = 'running'

          AND run.fence = NEW.fence

          AND lease.fence = run.fence

          AND lease.worker_id = NULLIF(
              current_setting('app.worker_id', true),
              ''
          )

          AND lease.lease_until <= run.deadline_at
    ) THEN
        RAISE EXCEPTION
            'Inconsistent reclaimed worker ownership'
            USING ERRCODE = '23514';
    END IF;

    RETURN NULL;
END;
$$;


REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_validate_reclaimed_ownership()
FROM PUBLIC;


DROP TRIGGER IF EXISTS ai_validate_reclaimed_ownership
ON public.ai_research_runs;

CREATE CONSTRAINT TRIGGER ai_validate_reclaimed_ownership
AFTER UPDATE
ON public.ai_research_runs
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
WHEN (
    OLD.status = 'running'
    AND NEW.status = 'running'
    AND OLD.fence IS DISTINCT FROM NEW.fence
)
EXECUTE FUNCTION public.ai_validate_reclaimed_ownership();

COMMIT;
