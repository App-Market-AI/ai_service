\set ON_ERROR_STOP on

BEGIN;

SET LOCAL lock_timeout = '5s';

SET LOCAL ROLE ai_schema_owner;

-- ============================================================
-- Защищённый журнал атомарности финализации.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.ai_finalization_guard (
    run_id UUID PRIMARY KEY,

    tenant_id BIGINT NOT NULL,

    fence BIGINT NOT NULL CHECK (fence > 0),

    worker_id TEXT NOT NULL,

    finalization_request_id UUID NOT NULL,

    transaction_id XID8 NOT NULL,

    tenant_capacity_released BOOLEAN NOT NULL DEFAULT FALSE,

    shard_capacity_released BOOLEAN NOT NULL DEFAULT FALSE,

    lease_deleted BOOLEAN NOT NULL DEFAULT FALSE,

    result_created BOOLEAN NOT NULL DEFAULT FALSE,

    event_created BOOLEAN NOT NULL DEFAULT FALSE,

    receipt_completed BOOLEAN NOT NULL DEFAULT FALSE,

    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

REVOKE ALL PRIVILEGES
ON TABLE public.ai_finalization_guard
FROM PUBLIC, ai_api, ai_execution, ai_claim,
     ai_maintenance, ai_finalization;


-- ============================================================
-- Регистрация терминального перехода.
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_register_finalization_guard()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF session_user <> 'ai_finalization' THEN
        RETURN NEW;
    END IF;

    IF OLD.status <> 'running'
       OR NEW.status NOT IN ('succeeded', 'failed')
    THEN
        RETURN NEW;
    END IF;

    INSERT INTO public.ai_finalization_guard (
        run_id,
        tenant_id,
        fence,
        worker_id,
        finalization_request_id,
        transaction_id
    )
    VALUES (
        NEW.run_id,
        NEW.tenant_id,
        NEW.fence,
        NULLIF(
            current_setting('app.worker_id', true),
            ''
        ),
        NULLIF(
            current_setting(
                'app.finalization_request_id',
                true
            ),
            ''
        )::UUID,
        pg_current_xact_id()
    );

    RETURN NEW;
END;
$$;

REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_register_finalization_guard()
FROM PUBLIC;

DROP TRIGGER IF EXISTS ai_register_finalization_guard
ON public.ai_research_runs;

CREATE TRIGGER ai_register_finalization_guard
AFTER UPDATE
ON public.ai_research_runs
FOR EACH ROW
EXECUTE FUNCTION public.ai_register_finalization_guard();


-- ============================================================
-- Контроль освобождения Tenant Capacity.
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_track_finalization_tenant_release()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF session_user <> 'ai_finalization' THEN
        RETURN NEW;
    END IF;

    UPDATE public.ai_finalization_guard
    SET tenant_capacity_released = TRUE

    WHERE run_id = NULLIF(
        current_setting('app.run_id', true),
        ''
    )::UUID

      AND tenant_id = OLD.tenant_id

      AND fence = NULLIF(
          current_setting('app.fence', true),
          ''
      )::BIGINT

      AND worker_id = current_setting(
          'app.worker_id',
          true
      )

      AND finalization_request_id = NULLIF(
          current_setting(
              'app.finalization_request_id',
              true
          ),
          ''
      )::UUID

      AND transaction_id = pg_current_xact_id()

      AND NOT tenant_capacity_released;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Missing or duplicate tenant capacity release'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_track_finalization_tenant_release()
FROM PUBLIC;

DROP TRIGGER IF EXISTS
    ai_track_finalization_tenant_release
ON public.ai_tenant_capacity;

CREATE TRIGGER ai_track_finalization_tenant_release
AFTER UPDATE
ON public.ai_tenant_capacity
FOR EACH ROW
EXECUTE FUNCTION
    public.ai_track_finalization_tenant_release();


-- ============================================================
-- Контроль освобождения Shard Capacity.
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_track_finalization_shard_release()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF session_user <> 'ai_finalization' THEN
        RETURN NEW;
    END IF;

    UPDATE public.ai_finalization_guard
    SET shard_capacity_released = TRUE

    WHERE run_id = NULLIF(
        current_setting('app.run_id', true),
        ''
    )::UUID

      AND tenant_id = NULLIF(
          current_setting('app.tenant_id', true),
          ''
      )::BIGINT

      AND fence = NULLIF(
          current_setting('app.fence', true),
          ''
      )::BIGINT

      AND worker_id = current_setting(
          'app.worker_id',
          true
      )

      AND finalization_request_id = NULLIF(
          current_setting(
              'app.finalization_request_id',
              true
          ),
          ''
      )::UUID

      AND transaction_id = pg_current_xact_id()

      AND tenant_capacity_released

      AND NOT shard_capacity_released;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Missing or duplicate shard capacity release'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_track_finalization_shard_release()
FROM PUBLIC;

DROP TRIGGER IF EXISTS
    ai_track_finalization_shard_release
ON public.ai_capacity_shard;

CREATE TRIGGER ai_track_finalization_shard_release
AFTER UPDATE
ON public.ai_capacity_shard
FOR EACH ROW
EXECUTE FUNCTION
    public.ai_track_finalization_shard_release();


-- ============================================================
-- Контроль создания результата исследования.
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_track_finalization_result()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF session_user <> 'ai_finalization' THEN
        RETURN NEW;
    END IF;

    UPDATE public.ai_finalization_guard
    SET result_created = TRUE

    WHERE run_id = NEW.run_id

      AND transaction_id = pg_current_xact_id()

      AND NOT result_created;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Missing or duplicate finalization result'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_track_finalization_result()
FROM PUBLIC;

DROP TRIGGER IF EXISTS ai_track_finalization_result
ON public.ai_run_results;

CREATE TRIGGER ai_track_finalization_result
AFTER INSERT
ON public.ai_run_results
FOR EACH ROW
EXECUTE FUNCTION public.ai_track_finalization_result();


-- ============================================================
-- Контроль создания терминального события.
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_track_finalization_event()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF session_user <> 'ai_finalization' THEN
        RETURN NEW;
    END IF;

    IF NEW.type <> 'run_finished' THEN
        RAISE EXCEPTION
            'Unexpected finalization event type'
            USING ERRCODE = '42501';
    END IF;

    UPDATE public.ai_finalization_guard
    SET event_created = TRUE

    WHERE run_id = NEW.run_id

      AND transaction_id = pg_current_xact_id()

      AND result_created

      AND NOT event_created;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Missing or duplicate finalization event'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_track_finalization_event()
FROM PUBLIC;

DROP TRIGGER IF EXISTS ai_track_finalization_event
ON public.ai_run_events;

CREATE TRIGGER ai_track_finalization_event
AFTER INSERT
ON public.ai_run_events
FOR EACH ROW
EXECUTE FUNCTION public.ai_track_finalization_event();


-- ============================================================
-- Контроль удаления Lease.
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_track_finalization_lease_delete()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF session_user <> 'ai_finalization' THEN
        RETURN OLD;
    END IF;

    UPDATE public.ai_finalization_guard
    SET lease_deleted = TRUE

    WHERE run_id = OLD.run_id

      AND worker_id = OLD.worker_id

      AND fence = OLD.fence

      AND transaction_id = pg_current_xact_id()

      AND result_created

      AND event_created

      AND tenant_capacity_released

      AND shard_capacity_released

      AND NOT lease_deleted;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Invalid finalization lease deletion'
            USING ERRCODE = '42501';
    END IF;

    RETURN OLD;
END;
$$;

REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_track_finalization_lease_delete()
FROM PUBLIC;

DROP TRIGGER IF EXISTS ai_track_finalization_lease_delete
ON public.ai_run_leases;

CREATE TRIGGER ai_track_finalization_lease_delete
AFTER DELETE
ON public.ai_run_leases
FOR EACH ROW
EXECUTE FUNCTION
    public.ai_track_finalization_lease_delete();


-- ============================================================
-- Контроль завершения Command Receipt.
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_track_finalization_receipt()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF session_user <> 'ai_finalization' THEN
        RETURN NEW;
    END IF;

    IF NEW.response ->> 'status' <> 'applied' THEN
        IF EXISTS (
            SELECT 1
            FROM public.ai_finalization_guard AS guard

            WHERE guard.transaction_id =
                pg_current_xact_id()

              AND guard.worker_id = NEW.caller_id

              AND guard.finalization_request_id =
                  NEW.command_id
        ) THEN
            RAISE EXCEPTION
                'Rejected receipt contains terminal mutations'
                USING ERRCODE = '42501';
        END IF;

        RETURN NEW;
    END IF;

    UPDATE public.ai_finalization_guard
    SET receipt_completed = TRUE

    WHERE run_id = (
        NEW.response ->> 'run_id'
    )::UUID

      AND tenant_id = (
          NEW.response ->> 'tenant_id'
      )::BIGINT

      AND fence = (
          NEW.response ->> 'fence'
      )::BIGINT

      AND worker_id = NEW.caller_id

      AND finalization_request_id = NEW.command_id

      AND transaction_id = pg_current_xact_id()

      AND result_created

      AND event_created

      AND tenant_capacity_released

      AND shard_capacity_released

      AND lease_deleted

      AND NOT receipt_completed;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Incomplete or duplicate finalization receipt'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_track_finalization_receipt()
FROM PUBLIC;

DROP TRIGGER IF EXISTS ai_track_finalization_receipt
ON public.ai_execution_commands;

CREATE TRIGGER ai_track_finalization_receipt
AFTER UPDATE
ON public.ai_execution_commands
FOR EACH ROW
EXECUTE FUNCTION public.ai_track_finalization_receipt();


-- ============================================================
-- Проверка полноты транзакции перед COMMIT.
-- ============================================================

CREATE OR REPLACE FUNCTION
public.ai_verify_finalization_atomicity()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS
$$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM public.ai_finalization_guard AS guard

        WHERE guard.run_id = NEW.run_id

          AND guard.transaction_id =
              pg_current_xact_id()

          AND guard.result_created

          AND guard.event_created

          AND guard.tenant_capacity_released

          AND guard.shard_capacity_released

          AND guard.lease_deleted

          AND guard.receipt_completed
    ) THEN
        RAISE EXCEPTION
            'Incomplete research finalization transaction'
            USING ERRCODE = '42501';
    END IF;

    -- После проверки временная запись больше не нужна.
    DELETE FROM public.ai_finalization_guard

    WHERE run_id = NEW.run_id

      AND transaction_id = pg_current_xact_id();

    RETURN NULL;
END;
$$;

REVOKE ALL PRIVILEGES
ON FUNCTION public.ai_verify_finalization_atomicity()
FROM PUBLIC;

DROP TRIGGER IF EXISTS ai_verify_finalization_atomicity
ON public.ai_finalization_guard;

CREATE CONSTRAINT TRIGGER ai_verify_finalization_atomicity
AFTER INSERT
ON public.ai_finalization_guard
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION
    public.ai_verify_finalization_atomicity();

COMMIT;
