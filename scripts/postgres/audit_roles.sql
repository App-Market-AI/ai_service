-- Проверяет безопасную конфигурацию ролей AI Service.

DO
$$
DECLARE
    _invalid_roles TEXT;
BEGIN
    -- Проверяем наличие обязательных ролей.
    IF (
        SELECT COUNT(*)
        FROM pg_roles
        WHERE rolname IN (
            'ai_schema_owner',
            'ai_migrator',
            'ai_api_runtime',
            'ai_execution_runtime',
            'ai_maintenance_runtime',
            'ai_api',
            'ai_execution',
            'ai_maintenance'
        )
    ) <> 8 THEN
        RAISE EXCEPTION
            'Required AI Service roles are missing';
    END IF;

    -- Запрещаем административные атрибуты.
    SELECT string_agg(rolname, ', ')
    INTO _invalid_roles
    FROM pg_roles
    WHERE rolname IN (
        'ai_schema_owner',
        'ai_migrator',
        'ai_api_runtime',
        'ai_execution_runtime',
        'ai_maintenance_runtime',
        'ai_api',
        'ai_execution',
        'ai_maintenance'
    )
    AND (
        rolsuper
        OR rolcreatedb
        OR rolcreaterole
        OR rolreplication
        OR rolbypassrls
    );

    IF _invalid_roles IS NOT NULL THEN
        RAISE EXCEPTION
            'Unsafe AI Service roles: %',
            _invalid_roles;
    END IF;

    -- Проверяем роли, не предназначенные для подключения.
    IF EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname IN (
            'ai_schema_owner',
            'ai_api_runtime',
            'ai_execution_runtime',
            'ai_maintenance_runtime'
        )
        AND rolcanlogin
    ) THEN
        RAISE EXCEPTION
            'Group roles must not have LOGIN';
    END IF;

    -- Проверяем роли подключения.
    IF EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname IN (
            'ai_migrator',
            'ai_api',
            'ai_execution',
            'ai_maintenance'
        )
        AND NOT rolcanlogin
    ) THEN
        RAISE EXCEPTION
            'Connection roles must have LOGIN';
    END IF;

    -- Проверяем ожидаемые memberships.
    IF (
        SELECT COUNT(*)
        FROM pg_auth_members AS membership
        JOIN pg_roles AS granted_role
            ON granted_role.oid = membership.roleid
        JOIN pg_roles AS member_role
            ON member_role.oid = membership.member
        WHERE NOT membership.admin_option
          AND (
            (
                granted_role.rolname = 'ai_schema_owner'
                AND member_role.rolname = 'ai_migrator'
                AND NOT membership.inherit_option
                AND membership.set_option
            )
            OR (
                granted_role.rolname = 'ai_api_runtime'
                AND member_role.rolname = 'ai_api'
                AND membership.inherit_option
                AND NOT membership.set_option
            )
            OR (
                granted_role.rolname = 'ai_execution_runtime'
                AND member_role.rolname = 'ai_execution'
                AND membership.inherit_option
                AND NOT membership.set_option
            )
            OR (
                granted_role.rolname = 'ai_maintenance_runtime'
                AND member_role.rolname = 'ai_maintenance'
                AND membership.inherit_option
                AND NOT membership.set_option
            )
        )
    ) <> 4 THEN
        RAISE EXCEPTION
            'Invalid AI Service role memberships';
    END IF;

    -- Запрещаем неожиданные memberships защищённых ролей.
    IF EXISTS (
        SELECT 1
        FROM pg_auth_members AS membership
        JOIN pg_roles AS granted_role
            ON granted_role.oid = membership.roleid
        JOIN pg_roles AS member_role
            ON member_role.oid = membership.member
        WHERE member_role.rolname IN (
            'ai_schema_owner',
            'ai_migrator',
            'ai_api_runtime',
            'ai_execution_runtime',
            'ai_maintenance_runtime',
            'ai_api',
            'ai_execution',
            'ai_maintenance'
        )
        AND NOT (
            (
                granted_role.rolname = 'ai_schema_owner'
                AND member_role.rolname = 'ai_migrator'
            )
            OR (
                granted_role.rolname = 'ai_api_runtime'
                AND member_role.rolname = 'ai_api'
            )
            OR (
                granted_role.rolname = 'ai_execution_runtime'
                AND member_role.rolname = 'ai_execution'
            )
            OR (
                granted_role.rolname = 'ai_maintenance_runtime'
                AND member_role.rolname = 'ai_maintenance'
            )
        )
    ) THEN
        RAISE EXCEPTION
            'Unexpected AI Service role membership';
    END IF;
END;
$$;

SELECT
    rolname AS role_name,
    rolcanlogin AS can_login,
    rolsuper AS superuser,
    rolcreatedb AS create_database,
    rolcreaterole AS create_role,
    rolreplication AS replication,
    rolbypassrls AS bypass_rls
FROM pg_roles
WHERE rolname IN (
    'ai_schema_owner',
    'ai_migrator',
    'ai_api_runtime',
    'ai_execution_runtime',
    'ai_maintenance_runtime',
    'ai_api',
    'ai_execution',
    'ai_maintenance'
)
ORDER BY rolname;
