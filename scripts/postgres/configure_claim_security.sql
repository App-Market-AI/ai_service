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
    model_policy_version
)
ON public.ai_research_runs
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
    status = 'accepted'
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
    worker_id =
        NULLIF(
            current_setting('app.worker_id', true),
            ''
        )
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
    type = 'run_started'

    AND EXISTS (
        SELECT 1

        FROM public.ai_research_runs AS run

        JOIN public.ai_run_leases AS lease
            ON lease.run_id = run.run_id

        WHERE run.run_id = ai_run_events.run_id

          AND run.status = 'running'

          AND run.event_seq = ai_run_events.seq

          AND lease.fence = run.fence

          AND lease.worker_id =
                NULLIF(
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

COMMIT;
