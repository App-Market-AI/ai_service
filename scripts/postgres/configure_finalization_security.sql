\set ON_ERROR_STOP on

BEGIN;

SET LOCAL lock_timeout = '5s';

SET LOCAL ROLE ai_schema_owner;

GRANT USAGE
ON SCHEMA public
TO ai_finalization;

GRANT USAGE
ON TYPE public.run_status
TO ai_finalization;

-- ============================================================
-- Execution Commands
-- ============================================================

GRANT SELECT
ON public.ai_execution_commands
TO ai_finalization;

GRANT INSERT (
    command_type,
    caller_id,
    command_id,
    request_hash,
    created_at,
    expires_at
)
ON public.ai_execution_commands
TO ai_finalization;

GRANT UPDATE (
    response,
    completed_at
)
ON public.ai_execution_commands
TO ai_finalization;


DROP POLICY IF EXISTS ai_finalization_commands_policy
ON public.ai_execution_commands;

CREATE POLICY ai_finalization_commands_policy
ON public.ai_execution_commands
FOR ALL
TO ai_finalization
USING (
    command_type = 'research_finalization'

    AND caller_id = NULLIF(
        current_setting('app.worker_id', true),
        ''
    )

    AND command_id = NULLIF(
        current_setting('app.finalization_request_id', true),
        ''
    )::UUID
)
WITH CHECK (
    command_type = 'research_finalization'

    AND caller_id = NULLIF(
        current_setting('app.worker_id', true),
        ''
    )

    AND command_id = NULLIF(
        current_setting('app.finalization_request_id', true),
        ''
    )::UUID
);

-- ============================================================
-- Research Registry
-- ============================================================

GRANT SELECT (
    run_id,
    tenant_id,
    user_id,
    status,
    attempt,
    fence,
    event_seq,
    cancel_requested,
    deadline_at,
    result_kind,
    error_code,
    finished_at,
    expires_at,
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
    tool_calls,
    budget_overrun,
    usage_estimated,
    usage_version
)
ON public.ai_research_runs
TO ai_finalization;

GRANT UPDATE (
    status,
    result_kind,
    error_code,
    finished_at,
    expires_at,
    event_seq
)
ON public.ai_research_runs
TO ai_finalization;

DROP POLICY IF EXISTS ai_runs_finalization_select_policy
ON public.ai_research_runs;

CREATE POLICY ai_runs_finalization_select_policy
ON public.ai_research_runs
FOR SELECT
TO ai_finalization
USING (
    tenant_id = NULLIF(
        current_setting('app.tenant_id', true),
        ''
    )::BIGINT

    AND run_id = NULLIF(
        current_setting('app.run_id', true),
        ''
    )::UUID

    AND fence = NULLIF(
        current_setting('app.fence', true),
        ''
    )::BIGINT
);

DROP POLICY IF EXISTS ai_runs_finalization_update_policy
ON public.ai_research_runs;

CREATE POLICY ai_runs_finalization_update_policy
ON public.ai_research_runs
FOR UPDATE
TO ai_finalization
USING (
    status = 'running'

    AND tenant_id = NULLIF(
        current_setting('app.tenant_id', true),
        ''
    )::BIGINT

    AND run_id = NULLIF(
        current_setting('app.run_id', true),
        ''
    )::UUID

    AND fence = NULLIF(
        current_setting('app.fence', true),
        ''
    )::BIGINT
)
WITH CHECK (
    status IN ('succeeded', 'failed')

    AND tenant_id = NULLIF(
        current_setting('app.tenant_id', true),
        ''
    )::BIGINT

    AND run_id = NULLIF(
        current_setting('app.run_id', true),
        ''
    )::UUID

    AND fence = NULLIF(
        current_setting('app.fence', true),
        ''
    )::BIGINT
);

-- ============================================================
-- Worker Lease
-- ============================================================

GRANT SELECT (
    run_id,
    worker_id,
    fence,
    heartbeat_at,
    lease_until
)
ON public.ai_run_leases
TO ai_finalization;

GRANT DELETE
ON public.ai_run_leases
TO ai_finalization;

-- Минимальная UPDATE-привилегия для SELECT FOR UPDATE.
GRANT UPDATE (
    lease_until
)
ON public.ai_run_leases
TO ai_finalization;

DROP POLICY IF EXISTS ai_finalization_lease_select_policy
ON public.ai_run_leases;

CREATE POLICY ai_finalization_lease_select_policy
ON public.ai_run_leases
FOR SELECT
TO ai_finalization
USING (
    run_id = NULLIF(
        current_setting('app.run_id', true),
        ''
    )::UUID

    AND worker_id = NULLIF(
        current_setting('app.worker_id', true),
        ''
    )

    AND fence = NULLIF(
        current_setting('app.fence', true),
        ''
    )::BIGINT

    AND EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run
        WHERE run.run_id = ai_run_leases.run_id
          AND run.fence = ai_run_leases.fence
    )
);

DROP POLICY IF EXISTS ai_finalization_lease_lock_policy
ON public.ai_run_leases;

CREATE POLICY ai_finalization_lease_lock_policy
ON public.ai_run_leases
FOR UPDATE
TO ai_finalization
USING (
    run_id = NULLIF(
        current_setting('app.run_id', true),
        ''
    )::UUID

    AND worker_id = NULLIF(
        current_setting('app.worker_id', true),
        ''
    )

    AND fence = NULLIF(
        current_setting('app.fence', true),
        ''
    )::BIGINT

    AND EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run
        WHERE run.run_id = ai_run_leases.run_id
          AND run.fence = ai_run_leases.fence
    )
)
WITH CHECK (FALSE);

DROP POLICY IF EXISTS ai_finalization_lease_delete_policy
ON public.ai_run_leases;

CREATE POLICY ai_finalization_lease_delete_policy
ON public.ai_run_leases
FOR DELETE
TO ai_finalization
USING (
    run_id = NULLIF(
        current_setting('app.run_id', true),
        ''
    )::UUID

    AND worker_id = NULLIF(
        current_setting('app.worker_id', true),
        ''
    )

    AND fence = NULLIF(
        current_setting('app.fence', true),
        ''
    )::BIGINT

    AND EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run
        WHERE run.run_id = ai_run_leases.run_id
          AND run.fence = ai_run_leases.fence
          AND run.status IN ('succeeded', 'failed')
    )
);

-- ============================================================
-- Tenant Capacity
-- ============================================================

GRANT SELECT (
    tenant_id,
    shard_id,
    active_runs
)
ON public.ai_tenant_capacity
TO ai_finalization;

GRANT UPDATE (
    active_runs
)
ON public.ai_tenant_capacity
TO ai_finalization;


DROP POLICY IF EXISTS ai_tenant_capacity_finalization_policy
ON public.ai_tenant_capacity;

CREATE POLICY ai_tenant_capacity_finalization_policy
ON public.ai_tenant_capacity
FOR ALL
TO ai_finalization
USING (
    tenant_id = NULLIF(
        current_setting('app.tenant_id', true),
        ''
    )::BIGINT
)
WITH CHECK (
    tenant_id = NULLIF(
        current_setting('app.tenant_id', true),
        ''
    )::BIGINT
);

-- ============================================================
-- Shard Capacity
-- ============================================================

GRANT SELECT (
    shard_id,
    active_runs
)
ON public.ai_capacity_shard
TO ai_finalization;

GRANT UPDATE (
    active_runs
)
ON public.ai_capacity_shard
TO ai_finalization;

-- ============================================================
-- Terminal Result
-- ============================================================

GRANT INSERT (
    run_id,
    answer,
    result_schema_version,
    usage,
    warnings,
    usage_version,
    created_at,
    finalized_at
)
ON public.ai_run_results
TO ai_finalization;

DROP POLICY IF EXISTS ai_finalization_result_insert_policy
ON public.ai_run_results;

CREATE POLICY ai_finalization_result_insert_policy
ON public.ai_run_results
FOR INSERT
TO ai_finalization
WITH CHECK (
    EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run
        WHERE run.run_id = ai_run_results.run_id

          AND run.status IN ('succeeded', 'failed')

          AND run.finished_at =
              ai_run_results.finalized_at

          AND run.finished_at =
              ai_run_results.created_at

          AND run.usage_version =
              ai_run_results.usage_version

          AND (
              (
                  run.status = 'succeeded'

                  AND ai_run_results.answer IS NOT NULL

                  AND ai_run_results.result_schema_version
                      IS NOT NULL
              )
              OR
              (
                  run.status = 'failed'

                  AND ai_run_results.answer IS NULL

                  AND ai_run_results.result_schema_version
                      IS NULL
              )
          )
    )
);

-- ============================================================
-- Terminal Event
-- ============================================================

GRANT INSERT (
    run_id,
    seq,
    type,
    payload,
    created_at
)
ON public.ai_run_events
TO ai_finalization;


DROP POLICY IF EXISTS ai_finalization_event_insert_policy
ON public.ai_run_events;

CREATE POLICY ai_finalization_event_insert_policy
ON public.ai_run_events
FOR INSERT
TO ai_finalization
WITH CHECK (
    type = 'run_finished'

    AND EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run

        WHERE run.run_id = ai_run_events.run_id

          AND run.status IN ('succeeded', 'failed')

          AND run.event_seq = ai_run_events.seq

          AND run.finished_at =
              ai_run_events.created_at

          AND ai_run_events.payload ->> 'status' =
              run.status::TEXT

          AND ai_run_events.payload ->> 'fence' =
              run.fence::TEXT

          AND ai_run_events.payload ->> 'attempt' =
              run.attempt::TEXT
    )
);

-- ============================================================
-- Research Transition Guard
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_guard_finalization_run_transition()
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

    _fence BIGINT := NULLIF(
        current_setting('app.fence', true),
        ''
    )::BIGINT;
BEGIN
    IF current_user <> 'ai_finalization' THEN
        RETURN NEW;
    END IF;

    IF _worker_id IS NULL OR _fence IS NULL THEN
        RAISE EXCEPTION
            'Missing finalization ownership context'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.status <> 'running'
       OR NEW.status NOT IN ('succeeded', 'failed')
    THEN
        RAISE EXCEPTION
            'Invalid finalization status transition'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.fence IS DISTINCT FROM _fence THEN
        RAISE EXCEPTION
            'Invalid finalization fence'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.cancel_requested THEN
        RAISE EXCEPTION
            'Cancelled research cannot be finalized'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.deadline_at <= _now THEN
        RAISE EXCEPTION
            'Research deadline exceeded'
            USING ERRCODE = '42501';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.ai_run_leases AS lease
        WHERE lease.run_id = OLD.run_id

          AND lease.worker_id = _worker_id

          AND lease.fence = OLD.fence

          AND lease.lease_until > _now
    ) THEN
        RAISE EXCEPTION
            'Finalization lease ownership is invalid'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.budget_reserved_usd <> 0
       OR OLD.tokens_reserved <> 0
       OR OLD.llm_calls_reserved <> 0
       OR OLD.budget_unknown_usd <> 0
       OR OLD.tokens_unknown <> 0
       OR OLD.llm_calls_unknown <> 0
    THEN
        RAISE EXCEPTION
            'Unresolved resource accounting'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.event_seq <> OLD.event_seq + 1 THEN
        RAISE EXCEPTION
            'Invalid terminal event sequence'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.finished_at IS NULL
       OR NEW.expires_at IS NULL
       OR NEW.finished_at > _now
       OR NEW.finished_at >= OLD.deadline_at
       OR NEW.expires_at <= NEW.finished_at
    THEN
        RAISE EXCEPTION
            'Invalid finalization timestamps'
            USING ERRCODE = '42501';
    END IF;

    -- Проверяем неизменяемость остальных полей Run.
    IF (
        to_jsonb(NEW) - ARRAY[
            'status',
            'result_kind',
            'error_code',
            'finished_at',
            'expires_at',
            'event_seq'
        ]
    ) IS DISTINCT FROM (
        to_jsonb(OLD) - ARRAY[
            'status',
            'result_kind',
            'error_code',
            'finished_at',
            'expires_at',
            'event_seq'
        ]
    ) THEN
        RAISE EXCEPTION
            'Unexpected finalization research mutation'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;


REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_guard_finalization_run_transition()
FROM PUBLIC;


DROP TRIGGER IF EXISTS ai_guard_finalization_run_transition
ON public.ai_research_runs;

CREATE TRIGGER ai_guard_finalization_run_transition
BEFORE UPDATE
ON public.ai_research_runs
FOR EACH ROW
EXECUTE FUNCTION public.ai_guard_finalization_run_transition();


-- ============================================================
-- Lease Mutation Guard
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_guard_finalization_lease_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF current_user = 'ai_finalization' THEN
        RAISE EXCEPTION
            'Finalization role cannot modify worker lease'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;


REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_guard_finalization_lease_mutation()
FROM PUBLIC;


DROP TRIGGER IF EXISTS ai_guard_finalization_lease_mutation
ON public.ai_run_leases;

CREATE TRIGGER ai_guard_finalization_lease_mutation
BEFORE UPDATE
ON public.ai_run_leases
FOR EACH ROW
EXECUTE FUNCTION public.ai_guard_finalization_lease_mutation();

-- ============================================================
-- Tenant Capacity Guard
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_guard_finalization_tenant_capacity()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF current_user <> 'ai_finalization' THEN
        RETURN NEW;
    END IF;

    IF NEW.active_runs <> OLD.active_runs - 1
       OR NEW.active_runs < 0
    THEN
        RAISE EXCEPTION
            'Invalid finalization tenant capacity transition'
            USING ERRCODE = '42501';
    END IF;

    IF (
        to_jsonb(NEW) - 'active_runs'
    ) IS DISTINCT FROM (
        to_jsonb(OLD) - 'active_runs'
    ) THEN
        RAISE EXCEPTION
            'Unexpected tenant capacity mutation'
            USING ERRCODE = '42501';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.ai_research_runs AS run

        JOIN public.ai_run_leases AS lease
            ON lease.run_id = run.run_id
           AND lease.fence = run.fence

        WHERE run.tenant_id = OLD.tenant_id
          AND run.status IN ('succeeded', 'failed')
    ) THEN
        RAISE EXCEPTION
            'Missing finalized research for tenant capacity release'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;


REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_guard_finalization_tenant_capacity()
FROM PUBLIC;


DROP TRIGGER IF EXISTS ai_guard_finalization_tenant_capacity
ON public.ai_tenant_capacity;

CREATE TRIGGER ai_guard_finalization_tenant_capacity
BEFORE UPDATE
ON public.ai_tenant_capacity
FOR EACH ROW
EXECUTE FUNCTION public.ai_guard_finalization_tenant_capacity();

-- ============================================================
-- Shard Capacity Guard
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_guard_finalization_shard_capacity()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF current_user <> 'ai_finalization' THEN
        RETURN NEW;
    END IF;

    IF NEW.active_runs <> OLD.active_runs - 1
       OR NEW.active_runs < 0
    THEN
        RAISE EXCEPTION
            'Invalid finalization shard capacity transition'
            USING ERRCODE = '42501';
    END IF;

    IF (
        to_jsonb(NEW) - 'active_runs'
    ) IS DISTINCT FROM (
        to_jsonb(OLD) - 'active_runs'
    ) THEN
        RAISE EXCEPTION
            'Unexpected shard capacity mutation'
            USING ERRCODE = '42501';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.ai_tenant_capacity AS tenant

        JOIN public.ai_research_runs AS run
            ON run.tenant_id = tenant.tenant_id

        JOIN public.ai_run_leases AS lease
            ON lease.run_id = run.run_id
           AND lease.fence = run.fence

        WHERE tenant.shard_id = OLD.shard_id
          AND run.status IN ('succeeded', 'failed')
    ) THEN
        RAISE EXCEPTION
            'Invalid shard ownership for finalization'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;


REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_guard_finalization_shard_capacity()
FROM PUBLIC;


DROP TRIGGER IF EXISTS ai_guard_finalization_shard_capacity
ON public.ai_capacity_shard;

CREATE TRIGGER ai_guard_finalization_shard_capacity
BEFORE UPDATE
ON public.ai_capacity_shard
FOR EACH ROW
EXECUTE FUNCTION public.ai_guard_finalization_shard_capacity();

-- ============================================================
-- Execution Command Guard
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_guard_finalization_command()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF current_user <> 'ai_finalization' THEN
        RETURN NEW;
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.completed_at IS NOT NULL
           OR NEW.response IS NOT NULL
        THEN
            RAISE EXCEPTION
                'New finalization command must be pending'
                USING ERRCODE = '42501';
        END IF;

        RETURN NEW;
    END IF;

    IF OLD.completed_at IS NOT NULL THEN
        RAISE EXCEPTION
            'Completed finalization receipt is immutable'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.completed_at IS NULL
       OR NEW.response IS NULL
       OR NEW.completed_at >= OLD.expires_at
    THEN
        RAISE EXCEPTION
            'Invalid finalization receipt completion'
            USING ERRCODE = '42501';
    END IF;

    IF (
        to_jsonb(NEW) - ARRAY[
            'response',
            'completed_at'
        ]
    ) IS DISTINCT FROM (
        to_jsonb(OLD) - ARRAY[
            'response',
            'completed_at'
        ]
    ) THEN
        RAISE EXCEPTION
            'Unexpected execution command mutation'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.response ->> 'run_id'
        IS DISTINCT FROM NULLIF(
            current_setting('app.run_id', true),
            ''
        )

       OR NEW.response ->> 'tenant_id'
        IS DISTINCT FROM NULLIF(
            current_setting('app.tenant_id', true),
            ''
        )

       OR NEW.response ->> 'fence'
        IS DISTINCT FROM NULLIF(
            current_setting('app.fence', true),
            ''
        )

       OR NEW.response ->> 'finalization_request_id'
        IS DISTINCT FROM NEW.command_id::TEXT
    THEN
        RAISE EXCEPTION
            'Finalization receipt identity mismatch'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.response ->> 'status' IS NULL
       OR NEW.response ->> 'status' NOT IN (
           'applied',
           'lease_lost',
           'cancel_requested',
           'deadline_exceeded',
           'already_terminal'
       )
    THEN
        RAISE EXCEPTION
            'Invalid finalization receipt status'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.response ->> 'status' = 'applied' THEN
        IF NOT EXISTS (
            SELECT 1
            FROM public.ai_research_runs AS run
            WHERE run.status IN ('succeeded', 'failed')
              AND run.status::TEXT =
                  NEW.response ->> 'run_status'
              AND run.event_seq::TEXT =
                  NEW.response ->> 'event_seq'
              AND run.finished_at = (
                  NEW.response ->> 'finalized_at'
              )::TIMESTAMPTZ
        ) THEN
            RAISE EXCEPTION
                'Missing terminal research for applied receipt'
                USING ERRCODE = '42501';
        END IF;

        IF EXISTS (
            SELECT 1
            FROM public.ai_run_leases
        ) THEN
            RAISE EXCEPTION
                'Finalized research still owns a lease'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;


REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_guard_finalization_command()
FROM PUBLIC;


DROP TRIGGER IF EXISTS ai_guard_finalization_command
ON public.ai_execution_commands;

CREATE TRIGGER ai_guard_finalization_command
BEFORE INSERT OR UPDATE
ON public.ai_execution_commands
FOR EACH ROW
EXECUTE FUNCTION public.ai_guard_finalization_command();

COMMIT;
