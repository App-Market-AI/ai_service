\set ON_ERROR_STOP on

BEGIN;

SET LOCAL lock_timeout = '5s';

SET LOCAL ROLE ai_schema_owner;


CREATE TABLE IF NOT EXISTS public.ai_maintenance_guard (
    run_id UUID PRIMARY KEY,

    transaction_id XID8 NOT NULL UNIQUE,

    tenant_id BIGINT NOT NULL,

    shard_id BIGINT,

    previous_status TEXT NOT NULL
        CHECK (
            previous_status IN ('accepted', 'running')
        ),

    target_status TEXT NOT NULL
        CHECK (
            target_status IN ('failed', 'cancelled')
        ),

    error_code TEXT,

    attempt INTEGER NOT NULL,

    fence BIGINT NOT NULL,

    event_seq BIGINT NOT NULL,

    usage_version BIGINT NOT NULL,

    finished_at TIMESTAMPTZ NOT NULL,

    tenant_capacity_released BOOLEAN NOT NULL DEFAULT FALSE,

    shard_capacity_released BOOLEAN NOT NULL DEFAULT FALSE,

    result_created BOOLEAN NOT NULL DEFAULT FALSE,

    event_created BOOLEAN NOT NULL DEFAULT FALSE,

    lease_deleted BOOLEAN NOT NULL DEFAULT FALSE,

    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);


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


    CREATE OR REPLACE FUNCTION
    public.ai_register_maintenance_guard()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
    AS
    $$
    BEGIN
        IF session_user NOT IN (
            'ai_maintenance',
            'ai_maintenance_runtime'
        ) THEN
            RETURN NEW;
        END IF;

        IF OLD.status NOT IN ('accepted', 'running')
            OR NEW.status NOT IN ('failed', 'cancelled')
        THEN
            RAISE EXCEPTION
                'Invalid maintenance guard transition'
                USING ERRCODE = '42501';
        END IF;

        INSERT INTO public.ai_maintenance_guard (
            run_id,
            transaction_id,
            tenant_id,
            previous_status,
            target_status,
            error_code,
            attempt,
            fence,
            event_seq,
            usage_version,
            finished_at
        )
        VALUES (
            NEW.run_id,
            pg_current_xact_id(),
            NEW.tenant_id,
            OLD.status::TEXT,
            NEW.status::TEXT,
            NEW.error_code::TEXT,
            NEW.attempt,
            NEW.fence,
            NEW.event_seq,
            NEW.usage_version,
            NEW.finished_at
        );

        RETURN NEW;
    END;
    $$;


    REVOKE ALL
    ON FUNCTION public.ai_register_maintenance_guard()
    FROM PUBLIC;


    DROP TRIGGER IF EXISTS ai_register_maintenance_guard
    ON public.ai_research_runs;


    CREATE TRIGGER ai_register_maintenance_guard
    AFTER UPDATE
    ON public.ai_research_runs
    FOR EACH ROW
    EXECUTE FUNCTION public.ai_register_maintenance_guard();

    CREATE OR REPLACE FUNCTION
    public.ai_track_maintenance_tenant_release()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
    AS
    $$
    DECLARE
        _guard public.ai_maintenance_guard%ROWTYPE;
    BEGIN
        IF session_user NOT IN (
            'ai_maintenance',
            'ai_maintenance_runtime'
        ) THEN
            RETURN NEW;
        END IF;

        SELECT *
        INTO _guard
        FROM public.ai_maintenance_guard
        WHERE transaction_id = pg_current_xact_id()
          AND tenant_id = OLD.tenant_id;

        IF NOT FOUND OR _guard.tenant_capacity_released THEN
            RAISE EXCEPTION
                'Missing or duplicate maintenance tenant capacity release'
                USING ERRCODE = '42501';
        END IF;

        -- Разрешено изменять только счётчики Capacity.
        IF (
            to_jsonb(NEW) - ARRAY[
                'pending_runs',
                'active_runs'
            ]
        ) IS DISTINCT FROM (
            to_jsonb(OLD) - ARRAY[
                'pending_runs',
                'active_runs'
            ]
        ) THEN
            RAISE EXCEPTION
                'Maintenance attempted to modify protected tenant fields'
                USING ERRCODE = '42501';
        END IF;

        IF _guard.previous_status = 'accepted' THEN
            IF NEW.pending_runs <> OLD.pending_runs - 1
                OR NEW.active_runs <> OLD.active_runs
            THEN
                RAISE EXCEPTION
                    'Invalid maintenance pending tenant capacity release'
                    USING ERRCODE = '42501';
            END IF;
        ELSE
            IF NEW.active_runs <> OLD.active_runs - 1
                OR NEW.pending_runs <> OLD.pending_runs
            THEN
                RAISE EXCEPTION
                    'Invalid maintenance active tenant capacity release'
                    USING ERRCODE = '42501';
            END IF;
        END IF;

        UPDATE public.ai_maintenance_guard
        SET
            tenant_capacity_released = TRUE,
            shard_id = OLD.shard_id
        WHERE run_id = _guard.run_id
          AND transaction_id = pg_current_xact_id();

        RETURN NEW;
    END;
    $$;


    REVOKE ALL
    ON FUNCTION public.ai_track_maintenance_tenant_release()
    FROM PUBLIC;


    DROP TRIGGER IF EXISTS ai_track_maintenance_tenant_release
    ON public.ai_tenant_capacity;


    CREATE TRIGGER ai_track_maintenance_tenant_release
    AFTER UPDATE
    ON public.ai_tenant_capacity
    FOR EACH ROW
    EXECUTE FUNCTION public.ai_track_maintenance_tenant_release();

    CREATE OR REPLACE FUNCTION
    public.ai_track_maintenance_shard_release()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
    AS
    $$
    DECLARE
        _guard public.ai_maintenance_guard%ROWTYPE;
    BEGIN
        IF session_user NOT IN (
            'ai_maintenance',
            'ai_maintenance_runtime'
        ) THEN
            RETURN NEW;
        END IF;

        SELECT *
        INTO _guard
        FROM public.ai_maintenance_guard
        WHERE transaction_id = pg_current_xact_id()
          AND shard_id = OLD.shard_id
          AND tenant_capacity_released;

        IF NOT FOUND OR _guard.shard_capacity_released THEN
            RAISE EXCEPTION
                'Missing or duplicate maintenance shard capacity release'
                USING ERRCODE = '42501';
        END IF;

        IF (
            to_jsonb(NEW) - ARRAY[
                'pending_runs',
                'active_runs'
            ]
        ) IS DISTINCT FROM (
            to_jsonb(OLD) - ARRAY[
                'pending_runs',
                'active_runs'
            ]
        ) THEN
            RAISE EXCEPTION
                'Maintenance attempted to modify protected shard fields'
                USING ERRCODE = '42501';
        END IF;

        IF _guard.previous_status = 'accepted' THEN
            IF NEW.pending_runs <> OLD.pending_runs - 1
                OR NEW.active_runs <> OLD.active_runs
            THEN
                RAISE EXCEPTION
                    'Invalid maintenance pending shard capacity release'
                    USING ERRCODE = '42501';
            END IF;
        ELSE
            IF NEW.active_runs <> OLD.active_runs - 1
                OR NEW.pending_runs <> OLD.pending_runs
            THEN
                RAISE EXCEPTION
                    'Invalid maintenance active shard capacity release'
                    USING ERRCODE = '42501';
            END IF;
        END IF;

        UPDATE public.ai_maintenance_guard
        SET shard_capacity_released = TRUE
        WHERE run_id = _guard.run_id
          AND transaction_id = pg_current_xact_id();

        RETURN NEW;
    END;
    $$;


    REVOKE ALL
    ON FUNCTION public.ai_track_maintenance_shard_release()
    FROM PUBLIC;


    DROP TRIGGER IF EXISTS ai_track_maintenance_shard_release
    ON public.ai_capacity_shard;


    CREATE TRIGGER ai_track_maintenance_shard_release
    AFTER UPDATE
    ON public.ai_capacity_shard
    FOR EACH ROW
    EXECUTE FUNCTION public.ai_track_maintenance_shard_release();

    CREATE OR REPLACE FUNCTION
    public.ai_track_maintenance_result()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
    AS
    $$
    BEGIN
        IF session_user NOT IN (
            'ai_maintenance',
            'ai_maintenance_runtime'
        ) THEN
            RETURN NEW;
        END IF;

        IF NEW.answer IS NOT NULL
            OR NEW.result_schema_version IS NOT NULL
        THEN
            RAISE EXCEPTION
                'Maintenance cannot create a successful answer'
                USING ERRCODE = '42501';
        END IF;

        UPDATE public.ai_maintenance_guard
        SET result_created = TRUE

        WHERE run_id = NEW.run_id

          AND transaction_id = pg_current_xact_id()

          AND usage_version = NEW.usage_version

          AND finished_at = NEW.finalized_at

          AND finished_at = NEW.created_at

          AND tenant_capacity_released

          AND shard_capacity_released

          AND NOT result_created;

        IF NOT FOUND THEN
            RAISE EXCEPTION
                'Invalid maintenance result creation'
                USING ERRCODE = '42501';
        END IF;

        RETURN NEW;
    END;
    $$;


    REVOKE ALL
    ON FUNCTION public.ai_track_maintenance_result()
    FROM PUBLIC;


    DROP TRIGGER IF EXISTS ai_track_maintenance_result
    ON public.ai_run_results;


    CREATE TRIGGER ai_track_maintenance_result
    AFTER INSERT
    ON public.ai_run_results
    FOR EACH ROW
    EXECUTE FUNCTION public.ai_track_maintenance_result();

    CREATE OR REPLACE FUNCTION
    public.ai_track_maintenance_event()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
    AS
    $$
    BEGIN
        IF session_user NOT IN (
            'ai_maintenance',
            'ai_maintenance_runtime'
        ) THEN
            RETURN NEW;
        END IF;

        IF NEW.type <> 'run_finished' THEN
            RAISE EXCEPTION
                'Invalid maintenance event type'
                USING ERRCODE = '42501';
        END IF;

        UPDATE public.ai_maintenance_guard
        SET event_created = TRUE

        WHERE run_id = NEW.run_id

          AND transaction_id = pg_current_xact_id()

          AND event_seq = NEW.seq

          AND finished_at = NEW.created_at

          AND target_status = NEW.payload ->> 'status'

          AND attempt::TEXT = NEW.payload ->> 'attempt'

          AND fence::TEXT = NEW.payload ->> 'fence'

          AND error_code IS NOT DISTINCT FROM (
              NEW.payload ->> 'error_code'
          )

          AND NEW.payload ->> 'source' = 'maintenance'

          AND result_created

          AND NOT event_created;

        IF NOT FOUND THEN
            RAISE EXCEPTION
                'Invalid maintenance terminal event'
                USING ERRCODE = '42501';
        END IF;

        RETURN NEW;
    END;
    $$;


    REVOKE ALL
    ON FUNCTION public.ai_track_maintenance_event()
    FROM PUBLIC;


    DROP TRIGGER IF EXISTS ai_track_maintenance_event
    ON public.ai_run_events;


    CREATE TRIGGER ai_track_maintenance_event
    AFTER INSERT
    ON public.ai_run_events
    FOR EACH ROW
    EXECUTE FUNCTION public.ai_track_maintenance_event();

    CREATE OR REPLACE FUNCTION
    public.ai_track_maintenance_lease_delete()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
    AS
    $$
    BEGIN
        IF session_user NOT IN (
            'ai_maintenance',
            'ai_maintenance_runtime'
        ) THEN
            RETURN OLD;
        END IF;

        UPDATE public.ai_maintenance_guard
        SET lease_deleted = TRUE

        WHERE run_id = OLD.run_id

          AND transaction_id = pg_current_xact_id()

          AND previous_status = 'running'

          AND fence = OLD.fence

          AND tenant_capacity_released

          AND shard_capacity_released

          AND result_created

          AND event_created

          AND NOT lease_deleted;

        IF NOT FOUND THEN
            RAISE EXCEPTION
                'Invalid maintenance lease deletion'
                USING ERRCODE = '42501';
        END IF;

        RETURN OLD;
    END;
    $$;


    REVOKE ALL
    ON FUNCTION public.ai_track_maintenance_lease_delete()
    FROM PUBLIC;


    DROP TRIGGER IF EXISTS ai_track_maintenance_lease_delete
    ON public.ai_run_leases;


    CREATE TRIGGER ai_track_maintenance_lease_delete
    AFTER DELETE
    ON public.ai_run_leases
    FOR EACH ROW
    EXECUTE FUNCTION public.ai_track_maintenance_lease_delete();

    CREATE OR REPLACE FUNCTION
    public.ai_verify_maintenance_atomicity()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
    AS
    $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1
            FROM public.ai_maintenance_guard AS guard

            WHERE guard.run_id = NEW.run_id

              AND guard.transaction_id = pg_current_xact_id()

              AND guard.tenant_capacity_released

              AND guard.shard_capacity_released

              AND guard.result_created

              AND guard.event_created

              AND (
                  (
                      guard.previous_status = 'accepted'
                      AND NOT guard.lease_deleted
                  )
                  OR
                  (
                      guard.previous_status = 'running'
                      AND guard.lease_deleted
                  )
              )
        ) THEN
            RAISE EXCEPTION
                'Incomplete maintenance finalization transaction'
                USING ERRCODE = '42501';
        END IF;

        DELETE FROM public.ai_maintenance_guard
        WHERE run_id = NEW.run_id
          AND transaction_id = pg_current_xact_id();

        RETURN NULL;
    END;
    $$;


    REVOKE ALL
    ON FUNCTION public.ai_verify_maintenance_atomicity()
    FROM PUBLIC;


    DROP TRIGGER IF EXISTS ai_verify_maintenance_atomicity
    ON public.ai_maintenance_guard;


    CREATE CONSTRAINT TRIGGER ai_verify_maintenance_atomicity
    AFTER INSERT
    ON public.ai_maintenance_guard
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION public.ai_verify_maintenance_atomicity();


    -- Удаление исследований будет выполняться отдельным
    -- Retention-механизмом, а не текущим Sweeper.
    REVOKE DELETE
    ON public.ai_research_runs
    FROM ai_maintenance_runtime, ai_maintenance;
COMMIT;
