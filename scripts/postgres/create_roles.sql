-- Создание ролей безопасности AI Service.
--
-- Скрипт выполняется администратором PostgreSQL.
-- Пароли и привилегии на объекты БД назначаются отдельно.
-- Повторный запуск допускается.

BEGIN;

DO
$$
BEGIN
    -- Владелец схемы и объектов AI Service.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_schema_owner'
    ) THEN
        CREATE ROLE ai_schema_owner
            NOLOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    -- Пользователь для выполнения Alembic migrations.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_migrator'
    ) THEN
        CREATE ROLE ai_migrator
            LOGIN
            NOINHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    -- Группа привилегий публичного API.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_api_runtime'
    ) THEN
        CREATE ROLE ai_api_runtime
            NOLOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    -- Группа привилегий исполнительной части Control Plane.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_execution_runtime'
    ) THEN
        CREATE ROLE ai_execution_runtime
            NOLOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    -- Группа привилегий фоновых процессов.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_maintenance_runtime'
    ) THEN
        CREATE ROLE ai_maintenance_runtime
            NOLOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    -- Пользователь подключения API.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_api'
    ) THEN
        CREATE ROLE ai_api
            LOGIN
            INHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    -- Пользователь подключения исполнительной части.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_execution'
    ) THEN
        CREATE ROLE ai_execution
            LOGIN
            INHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    -- Пользователь подключения фоновых процессов.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'ai_maintenance'
    ) THEN
        CREATE ROLE ai_maintenance
            LOGIN
            INHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    -- Пользователь транзакционной финализации исследований.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_roles
        WHERE rolname = 'ai_finalization'
    ) THEN
        CREATE ROLE ai_finalization
            NOLOGIN
            NOINHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;
END;
$$;

-- Migrator получает право явно переключиться
-- на роль владельца схемы.
GRANT ai_schema_owner TO ai_migrator
    WITH ADMIN FALSE, INHERIT FALSE, SET TRUE;

-- API наследует только собственные runtime-привилегии.
GRANT ai_api_runtime TO ai_api
    WITH ADMIN FALSE, INHERIT TRUE, SET FALSE;

-- Execution Control Plane наследует
-- только исполнительные привилегии.
GRANT ai_execution_runtime TO ai_execution
    WITH ADMIN FALSE, INHERIT TRUE, SET FALSE;

-- Фоновые процессы наследуют maintenance-привилегии.
GRANT ai_maintenance_runtime TO ai_maintenance
    WITH ADMIN FALSE, INHERIT TRUE, SET FALSE;

    DO
    $$
    DECLARE
        _role_id OID;
    BEGIN
        SELECT oid
        INTO _role_id
        FROM pg_catalog.pg_roles
        WHERE rolname = 'ai_finalization';

        IF _role_id IS NULL THEN
            RAISE EXCEPTION
                'Finalization role is missing';
        END IF;

        IF EXISTS (
            SELECT 1
            FROM pg_catalog.pg_roles
            WHERE oid = _role_id
              AND (
                  rolsuper
                  OR rolinherit
                  OR rolcreatedb
                  OR rolcreaterole
                  OR rolreplication
                  OR rolbypassrls
              )
        ) THEN
            RAISE EXCEPTION
                'Unsafe finalization role attributes';
        END IF;

        IF EXISTS (
            SELECT 1
            FROM pg_catalog.pg_auth_members
            WHERE member = _role_id
               OR roleid = _role_id
        ) THEN
            RAISE EXCEPTION
                'Unexpected finalization role membership';
        END IF;
    END;
    $$;

COMMIT;
