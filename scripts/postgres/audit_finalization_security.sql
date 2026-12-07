\set ON_ERROR_STOP on

DO
$$
DECLARE
    _column_name TEXT;
    _table_name TEXT;
BEGIN
    -- Проверяем атрибуты роли.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_roles
        WHERE rolname = 'ai_finalization'
          AND NOT rolsuper
          AND NOT rolinherit
          AND NOT rolcreatedb
          AND NOT rolcreaterole
          AND NOT rolreplication
          AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION
            'Invalid finalization role';
    END IF;

    -- Запрещаем создание объектов в public.
    IF has_schema_privilege(
        'ai_finalization',
        'public',
        'CREATE'
    ) THEN
        RAISE EXCEPTION
            'Unexpected finalization schema permission';
    END IF;

    -- Проверяем запрещённые Research UPDATE permissions.
    FOREACH _column_name IN ARRAY ARRAY[
        'tenant_id',
        'user_id',
        'attempt',
        'fence',
        'cancel_requested',
        'deadline_at',
        'budget_spent_usd',
        'budget_reserved_usd',
        'budget_unknown_usd',
        'tokens_in',
        'tokens_out',
        'tokens_reserved',
        'tokens_unknown',
        'llm_calls',
        'llm_calls_reserved',
        'llm_calls_unknown',
        'tool_calls'
    ]
    LOOP
        IF has_column_privilege(
            'ai_finalization',
            'public.ai_research_runs',
            _column_name,
            'UPDATE'
        ) THEN
            RAISE EXCEPTION
                'Unexpected finalization UPDATE permission: %',
                _column_name;
        END IF;
    END LOOP;

    -- Проверяем обязательные Research UPDATE permissions.
    FOREACH _column_name IN ARRAY ARRAY[
        'status',
        'result_kind',
        'error_code',
        'finished_at',
        'expires_at',
        'event_seq'
    ]
    LOOP
        IF NOT has_column_privilege(
            'ai_finalization',
            'public.ai_research_runs',
            _column_name,
            'UPDATE'
        ) THEN
            RAISE EXCEPTION
                'Missing finalization UPDATE permission: %',
                _column_name;
        END IF;
    END LOOP;

    -- Запрещаем изменение и удаление терминальных артефактов.
    FOREACH _table_name IN ARRAY ARRAY[
        'ai_run_results',
        'ai_run_events'
    ]
    LOOP
        IF has_any_column_privilege(
            'ai_finalization',
            'public.' || _table_name,
            'UPDATE'
        )
        OR has_table_privilege(
            'ai_finalization',
            'public.' || _table_name,
            'DELETE'
        )
        OR has_table_privilege(
            'ai_finalization',
            'public.' || _table_name,
            'TRUNCATE'
        ) THEN
            RAISE EXCEPTION
                'Unexpected terminal artifact permission: %',
                _table_name;
        END IF;
    END LOOP;

    -- Проверяем отсутствие доступа к другим артефактам.
    FOREACH _table_name IN ARRAY ARRAY[
        'ai_run_checkpoints',
        'ai_run_evidence',
        'ai_llm_operations'
    ]
    LOOP
        IF has_any_column_privilege(
            'ai_finalization',
            'public.' || _table_name,
            'SELECT'
        )
        OR has_any_column_privilege(
            'ai_finalization',
            'public.' || _table_name,
            'INSERT'
        )
        OR has_any_column_privilege(
            'ai_finalization',
            'public.' || _table_name,
            'UPDATE'
        )
        OR has_table_privilege(
            'ai_finalization',
            'public.' || _table_name,
            'DELETE'
        ) THEN
            RAISE EXCEPTION
                'Unexpected finalization artifact access: %',
                _table_name;
        END IF;
    END LOOP;

    -- Проверяем обязательные RLS-защищённые таблицы.
    FOREACH _table_name IN ARRAY ARRAY[
        'ai_execution_commands',
        'ai_research_runs',
        'ai_tenant_capacity',
        'ai_run_leases',
        'ai_run_results',
        'ai_run_events'
    ]
    LOOP
        IF NOT EXISTS (
            SELECT 1
            FROM pg_catalog.pg_class AS relation

            JOIN pg_catalog.pg_namespace AS namespace
                ON namespace.oid = relation.relnamespace

            WHERE namespace.nspname = 'public'
              AND relation.relname = _table_name
              AND relation.relrowsecurity
              AND relation.relforcerowsecurity

              AND pg_get_userbyid(relation.relowner)
                  = 'ai_schema_owner'
        ) THEN
            RAISE EXCEPTION
                'Invalid finalization RLS configuration: %',
                _table_name;
        END IF;
    END LOOP;

    -- Проверяем обязательные Research SELECT permissions.
    FOREACH _column_name IN ARRAY ARRAY[
        'run_id',
        'tenant_id',
        'user_id',
        'status',
        'attempt',
        'fence',
        'event_seq',
        'cancel_requested',
        'deadline_at',
        'result_kind',
        'error_code',
        'finished_at',
        'expires_at',
        'budget_spent_usd',
        'budget_reserved_usd',
        'budget_unknown_usd',
        'tokens_in',
        'tokens_out',
        'tokens_reserved',
        'tokens_unknown',
        'llm_calls',
        'llm_calls_reserved',
        'llm_calls_unknown',
        'tool_calls',
        'budget_overrun',
        'usage_estimated',
        'usage_version'
    ]
    LOOP
        IF NOT has_column_privilege(
            'ai_finalization',
            'public.ai_research_runs',
            _column_name,
            'SELECT'
        ) THEN
            RAISE EXCEPTION
                'Missing finalization SELECT permission: %',
                _column_name;
        END IF;
    END LOOP;

    RAISE NOTICE
        'Finalization security audit passed';
END;
$$;
