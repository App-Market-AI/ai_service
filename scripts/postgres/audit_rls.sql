-- Проверяет обязательную защиту Research Registry.

DO
$$
DECLARE
    _table_name TEXT;
    _protected BOOLEAN;
BEGIN
    FOREACH _table_name IN ARRAY ARRAY[
        'ai_research_runs',
        'ai_tenant_capacity',
        'ai_run_leases',
        'ai_run_events',
        'ai_run_results',
        'ai_run_metrics',
        'ai_run_evidence',
        'ai_run_checkpoints',
        'ai_llm_operations'
    ]
    LOOP
        SELECT
            c.relrowsecurity
            AND c.relforcerowsecurity
            AND pg_get_userbyid(c.relowner) = 'ai_schema_owner'
        INTO _protected
        FROM pg_class AS c
        JOIN pg_namespace AS n
            ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname = _table_name;

        IF _protected IS DISTINCT FROM TRUE THEN
            RAISE EXCEPTION
                'Invalid security configuration: %',
                _table_name;
        END IF;
    END LOOP;

    -- API не должен иметь доступ к внутренним артефактам.
    IF has_table_privilege(
        'ai_api',
        'public.ai_llm_operations',
        'SELECT'
    ) THEN
        RAISE EXCEPTION
            'Unexpected API access to LLM operations';
    END IF;

    IF has_table_privilege(
        'ai_api',
        'public.ai_run_checkpoints',
        'SELECT'
    ) THEN
        RAISE EXCEPTION
            'Unexpected API access to checkpoints';
    END IF;

    IF has_column_privilege(
        'ai_api',
        'public.ai_run_leases',
        'lease_until',
        'UPDATE'
    ) THEN
        RAISE EXCEPTION
            'Unexpected API lease update permission';
    END IF;

    IF has_column_privilege(
        'ai_api',
        'public.ai_research_runs',
        'tenant_id',
        'UPDATE'
    ) THEN
        RAISE EXCEPTION
            'Unexpected API tenant update permission';
    END IF;

    IF has_column_privilege(
        'ai_api',
        'public.ai_research_runs',
        'user_id',
        'UPDATE'
    ) THEN
        RAISE EXCEPTION
            'Unexpected API owner update permission';
    END IF;

    IF has_table_privilege(
        'ai_api',
        'public.ai_research_runs',
        'DELETE'
    ) THEN
        RAISE EXCEPTION
            'Unexpected API delete permission';
    END IF;

    IF has_schema_privilege(
        'ai_api',
        'public',
        'CREATE'
    ) THEN
        RAISE EXCEPTION
            'Unexpected API schema privileges';
    END IF;
END;
$$;
