\set ON_ERROR_STOP on

BEGIN;

SET LOCAL lock_timeout = '5s';

SET LOCAL ROLE ai_schema_owner;


-- ============================================================
-- Защита терминальных переходов Maintenance.
-- ============================================================

CREATE OR REPLACE FUNCTION public.ai_guard_maintenance_run_transition()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS
$$
DECLARE
    _now TIMESTAMPTZ := clock_timestamp();

    _lease_until TIMESTAMPTZ;

    _lease_fence BIGINT;
BEGIN
    -- Не изменяем поведение остальных runtime-ролей.
    IF current_user NOT IN (
        'ai_maintenance',
        'ai_maintenance_runtime'
    ) THEN
        RETURN NEW;
    END IF;

    -- Запрещаем изменение терминального исследования.
    IF OLD.status NOT IN ('accepted', 'running') THEN
        RAISE EXCEPTION
            'Maintenance cannot modify terminal research'
            USING ERRCODE = '42501';
    END IF;

    -- Maintenance не выполняет Claim или успешную финализацию.
    IF NEW.status NOT IN ('failed', 'cancelled') THEN
        RAISE EXCEPTION
            'Invalid maintenance terminal status'
            USING ERRCODE = '42501';
    END IF;

    -- Запрещаем завершение при несогласованном учёте.
    IF OLD.budget_reserved_usd <> 0
        OR OLD.budget_unknown_usd <> 0
        OR OLD.tokens_reserved <> 0
        OR OLD.tokens_unknown <> 0
        OR OLD.llm_calls_reserved <> 0
        OR OLD.llm_calls_unknown <> 0
    THEN
        RAISE EXCEPTION
            'Maintenance accounting is not settled'
            USING ERRCODE = '42501';
    END IF;

    -- Maintenance не может изменять посторонние поля Run.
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
            'Maintenance attempted to modify protected fields'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.result_kind IS NOT NULL THEN
        RAISE EXCEPTION
            'Maintenance cannot create a successful result kind'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.event_seq <> OLD.event_seq + 1 THEN
        RAISE EXCEPTION
            'Invalid maintenance event sequence'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.finished_at IS NULL
        OR NEW.finished_at > _now
        OR NEW.finished_at < OLD.created_at
        OR NEW.expires_at IS NULL
        OR NEW.expires_at <= NEW.finished_at
    THEN
        RAISE EXCEPTION
            'Invalid maintenance finalization timestamps'
            USING ERRCODE = '42501';
    END IF;

    -- Для RUNNING обязательно проверяем существующее владение.
    IF OLD.status = 'running' THEN
        SELECT
            lease_until,
            fence
        INTO
            _lease_until,
            _lease_fence
        FROM public.ai_run_leases
        WHERE run_id = OLD.run_id;

        IF NOT FOUND
            OR _lease_fence IS DISTINCT FROM OLD.fence
        THEN
            RAISE EXCEPTION
                'Maintenance research lease is inconsistent'
                USING ERRCODE = '42501';
        END IF;
    ELSE
        IF EXISTS (
            SELECT 1
            FROM public.ai_run_leases
            WHERE run_id = OLD.run_id
        ) THEN
            RAISE EXCEPTION
                'Accepted research has an unexpected lease'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    -- Deadline имеет приоритет над отменой и исчерпанием попыток.
    IF OLD.deadline_at <= _now THEN
        IF NEW.status <> 'failed'
            OR NEW.error_code IS DISTINCT FROM 'deadline_exceeded'
        THEN
            RAISE EXCEPTION
                'Invalid maintenance deadline transition'
                USING ERRCODE = '42501';
        END IF;

        RETURN NEW;
    END IF;

    -- ACCEPTED может быть отменён без ожидания Lease.
    IF OLD.status = 'accepted' THEN
        IF NOT OLD.cancel_requested
            OR NEW.status <> 'cancelled'
            OR NEW.error_code IS NOT NULL
        THEN
            RAISE EXCEPTION
                'Accepted research is not eligible for maintenance'
                USING ERRCODE = '42501';
        END IF;

        RETURN NEW;
    END IF;

    -- RUNNING с действующим Lease нельзя завершать досрочно.
    IF _lease_until > _now THEN
        RAISE EXCEPTION
            'Maintenance cannot finalize an active lease'
            USING ERRCODE = '42501';
    END IF;

    IF OLD.cancel_requested THEN
        IF NEW.status <> 'cancelled'
            OR NEW.error_code IS NOT NULL
        THEN
            RAISE EXCEPTION
                'Invalid maintenance cancellation transition'
                USING ERRCODE = '42501';
        END IF;

        RETURN NEW;
    END IF;

    -- До появления защищённого источника max_attempts
    -- не разрешаем этой роли произвольно завершать Run.
    -- Политика количества попыток согласована
    -- с PostgreSQL Reclaim Guard.
    IF OLD.attempt < 3 THEN
        RAISE EXCEPTION
            'Maintenance cannot finalize reclaimable research'
            USING ERRCODE = '42501';
    END IF;

    IF NEW.status <> 'failed'
        OR NEW.error_code IS DISTINCT FROM 'worker_lost'
    THEN
        RAISE EXCEPTION
            'Invalid maintenance worker-lost transition'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;


REVOKE ALL
ON FUNCTION public.ai_guard_maintenance_run_transition()
FROM PUBLIC;


DROP TRIGGER IF EXISTS ai_guard_maintenance_run_transition
ON public.ai_research_runs;


CREATE TRIGGER ai_guard_maintenance_run_transition
BEFORE UPDATE
ON public.ai_research_runs
FOR EACH ROW
EXECUTE FUNCTION public.ai_guard_maintenance_run_transition();


COMMIT;
