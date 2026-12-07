\set ON_ERROR_STOP on

DO
$$
DECLARE
    _role_name TEXT := 'ai_maintenance';

    _relation RECORD;

    _trigger RECORD;

    _actual_columns TEXT[];

    _table_name TEXT;

    _permission TEXT;
BEGIN
    -- ========================================================
    -- Проверка роли.
    -- ========================================================

    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_roles
        WHERE rolname = _role_name
          AND rolcanlogin
          AND NOT rolsuper
          AND NOT rolcreatedb
          AND NOT rolcreaterole
          AND NOT rolreplication
          AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION
            'Invalid maintenance runtime role';
    END IF;

    IF NOT pg_has_role(
        _role_name,
        'ai_maintenance_runtime',
        'USAGE'
    ) THEN
        RAISE EXCEPTION
            'Missing maintenance runtime membership';
    END IF;

    IF pg_has_role(
        _role_name,
        'ai_schema_owner',
        'MEMBER'
    )
    OR pg_has_role(
        _role_name,
        'ai_migrator',
        'MEMBER'
    ) THEN
        RAISE EXCEPTION
            'Unsafe maintenance role membership';
    END IF;

    IF has_schema_privilege(
        _role_name,
        'public',
        'CREATE'
    ) THEN
        RAISE EXCEPTION
            'Unexpected maintenance schema permission';
    END IF;


    -- ========================================================
    -- Проверка Guard Table.
    -- ========================================================

    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_class AS relation

        JOIN pg_catalog.pg_namespace AS namespace
          ON namespace.oid = relation.relnamespace

        WHERE namespace.nspname = 'public'

          AND relation.relname = 'ai_maintenance_guard'

          AND relation.relkind = 'r'

          AND pg_get_userbyid(relation.relowner)
              = 'ai_schema_owner'
    ) THEN
        RAISE EXCEPTION
            'Invalid maintenance guard table';
    END IF;


    FOREACH _permission IN ARRAY ARRAY[
        'SELECT',
        'INSERT',
        'UPDATE',
        'REFERENCES'
    ]
    LOOP
        IF has_any_column_privilege(
            _role_name,
            'public.ai_maintenance_guard',
            _permission
        ) THEN
            RAISE EXCEPTION
                'Unexpected maintenance guard permission: %',
                _permission;
        END IF;
    END LOOP;


    FOREACH _permission IN ARRAY ARRAY[
        'DELETE',
        'TRUNCATE',
        'TRIGGER'
    ]
    LOOP
        IF has_table_privilege(
            _role_name,
            'public.ai_maintenance_guard',
            _permission
        ) THEN
            RAISE EXCEPTION
                'Unexpected maintenance guard permission: %',
                _permission;
        END IF;
    END LOOP;


    -- ========================================================
    -- Проверка RLS.
    -- ========================================================

    FOREACH _table_name IN ARRAY ARRAY[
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
                'Invalid maintenance RLS configuration: %',
                _table_name;
        END IF;
    END LOOP;


    -- ========================================================
    -- Проверка обязательных разрешений.
    -- ========================================================

    FOR _relation IN
        SELECT *
        FROM (
            VALUES
                ('ai_research_runs', 'SELECT'),
                ('ai_tenant_capacity', 'SELECT'),
                ('ai_capacity_shard', 'SELECT'),
                ('ai_run_leases', 'SELECT'),
                ('ai_run_leases', 'DELETE'),
                ('ai_run_results', 'SELECT'),
                ('ai_run_results', 'INSERT'),
                ('ai_run_events', 'SELECT'),
                ('ai_run_events', 'INSERT')
        ) AS required(table_name, privilege)
    LOOP
        IF NOT has_table_privilege(
            _role_name,
            'public.' || _relation.table_name,
            _relation.privilege
        ) THEN
            RAISE EXCEPTION
                'Missing maintenance % permission: %',
                _relation.privilege,
                _relation.table_name;
        END IF;
    END LOOP;


    -- ========================================================
    -- Проверка запрещённых разрешений.
    -- ========================================================

    FOR _relation IN
        SELECT *
        FROM (
            VALUES
                ('ai_research_runs', 'DELETE'),
                ('ai_research_runs', 'TRUNCATE'),
                ('ai_research_runs', 'TRIGGER'),
                ('ai_tenant_capacity', 'DELETE'),
                ('ai_tenant_capacity', 'TRUNCATE'),
                ('ai_capacity_shard', 'DELETE'),
                ('ai_capacity_shard', 'TRUNCATE'),
                ('ai_run_leases', 'TRUNCATE'),
                ('ai_run_results', 'DELETE'),
                ('ai_run_results', 'TRUNCATE'),
                ('ai_run_events', 'DELETE'),
                ('ai_run_events', 'TRUNCATE')
        ) AS forbidden(table_name, privilege)
    LOOP
        IF has_table_privilege(
            _role_name,
            'public.' || _relation.table_name,
            _relation.privilege
        ) THEN
            RAISE EXCEPTION
                'Unexpected maintenance % permission: %',
                _relation.privilege,
                _relation.table_name;
        END IF;
    END LOOP;


    -- ========================================================
    -- Проверка точного набора UPDATE-колонок.
    -- ========================================================

    FOR _relation IN
        SELECT *
        FROM (
            VALUES
                (
                    'ai_research_runs',
                    ARRAY[
                        'error_code',
                        'event_seq',
                        'expires_at',
                        'finished_at',
                        'result_kind',
                        'status'
                    ]::TEXT[]
                ),
                (
                    'ai_tenant_capacity',
                    ARRAY[
                        'active_runs',
                        'pending_runs'
                    ]::TEXT[]
                ),
                (
                    'ai_capacity_shard',
                    ARRAY[
                        'active_runs',
                        'pending_runs'
                    ]::TEXT[]
                ),
                (
                    'ai_run_leases',
                    ARRAY[]::TEXT[]
                ),
                (
                    'ai_run_results',
                    ARRAY[]::TEXT[]
                ),
                (
                    'ai_run_events',
                    ARRAY[]::TEXT[]
                )
        ) AS expected(table_name, columns)
    LOOP
        SELECT COALESCE(
            array_agg(
                attribute.attname::TEXT
                ORDER BY attribute.attname::TEXT
            ),
            ARRAY[]::TEXT[]
        )
        INTO _actual_columns

        FROM pg_catalog.pg_attribute AS attribute

        JOIN pg_catalog.pg_class AS relation
          ON relation.oid = attribute.attrelid

        JOIN pg_catalog.pg_namespace AS namespace
          ON namespace.oid = relation.relnamespace

        WHERE namespace.nspname = 'public'

          AND relation.relname = _relation.table_name

          AND attribute.attnum > 0

          AND NOT attribute.attisdropped

          AND has_column_privilege(
              _role_name,
              relation.oid,
              attribute.attnum,
              'UPDATE'
          );


        IF _actual_columns IS DISTINCT FROM _relation.columns THEN
            RAISE EXCEPTION
                'Invalid maintenance UPDATE permissions: %, actual=%, expected=%',
                _relation.table_name,
                _actual_columns,
                _relation.columns;
        END IF;
    END LOOP;


    -- ========================================================
    -- Проверка защитных триггеров.
    -- ========================================================

    FOR _trigger IN
        SELECT *
        FROM (
            VALUES
                (
                    'ai_research_runs',
                    'ai_guard_maintenance_run_transition',
                    FALSE,
                    FALSE
                ),
                (
                    'ai_research_runs',
                    'ai_register_maintenance_guard',
                    TRUE,
                    FALSE
                ),
                (
                    'ai_tenant_capacity',
                    'ai_track_maintenance_tenant_release',
                    TRUE,
                    FALSE
                ),
                (
                    'ai_capacity_shard',
                    'ai_track_maintenance_shard_release',
                    TRUE,
                    FALSE
                ),
                (
                    'ai_run_results',
                    'ai_track_maintenance_result',
                    TRUE,
                    FALSE
                ),
                (
                    'ai_run_events',
                    'ai_track_maintenance_event',
                    TRUE,
                    FALSE
                ),
                (
                    'ai_run_leases',
                    'ai_track_maintenance_lease_delete',
                    TRUE,
                    FALSE
                ),
                (
                    'ai_maintenance_guard',
                    'ai_verify_maintenance_atomicity',
                    TRUE,
                    TRUE
                )
        ) AS expected(
            table_name,
            trigger_name,
            security_definer,
            deferred
        )
    LOOP
        IF NOT EXISTS (
            SELECT 1
            FROM pg_catalog.pg_trigger AS trigger

            JOIN pg_catalog.pg_class AS relation
              ON relation.oid = trigger.tgrelid

            JOIN pg_catalog.pg_namespace AS namespace
              ON namespace.oid = relation.relnamespace

            JOIN pg_catalog.pg_proc AS procedure
              ON procedure.oid = trigger.tgfoid

            JOIN pg_catalog.pg_namespace AS function_namespace
              ON function_namespace.oid = procedure.pronamespace

            WHERE namespace.nspname = 'public'

              AND relation.relname = _trigger.table_name

              AND trigger.tgname = _trigger.trigger_name

              AND NOT trigger.tgisinternal

              AND trigger.tgenabled IN ('O', 'A')

              AND procedure.proname = _trigger.trigger_name

              AND function_namespace.nspname = 'public'

              AND procedure.prosecdef = _trigger.security_definer

              AND trigger.tgdeferrable = _trigger.deferred

              AND trigger.tginitdeferred = _trigger.deferred

              AND pg_get_userbyid(procedure.proowner)
                  = 'ai_schema_owner'
        ) THEN
            RAISE EXCEPTION
                'Invalid maintenance trigger: %',
                _trigger.trigger_name;
        END IF;
    END LOOP;


    RAISE NOTICE
        'Maintenance security audit passed';
END;
$$;
