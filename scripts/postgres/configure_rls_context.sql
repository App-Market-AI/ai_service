-- Функции получения транзакционного контекста безопасности.

BEGIN;

SET LOCAL lock_timeout = '5s';

-- Администратор создаёт защищённую схему.
CREATE SCHEMA IF NOT EXISTS ai_security
    AUTHORIZATION ai_schema_owner;

-- Гарантируем корректного владельца при повторном provisioning.
ALTER SCHEMA ai_security
    OWNER TO ai_schema_owner;

-- Дальнейшие объекты создаются от имени владельца схемы.
SET LOCAL ROLE ai_schema_owner;

REVOKE ALL ON SCHEMA ai_security FROM PUBLIC;

GRANT USAGE ON SCHEMA ai_security TO
    ai_api_runtime,
    ai_execution_runtime,
    ai_maintenance_runtime;


CREATE OR REPLACE FUNCTION ai_security.current_tenant_id()
RETURNS BIGINT
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = pg_catalog
AS
$$
    SELECT CASE
        WHEN pg_input_is_valid(
            NULLIF(current_setting('app.tenant_id', true), ''),
            'bigint'
        )
        THEN CASE
            WHEN current_setting('app.tenant_id', true)::BIGINT > 0
            THEN current_setting('app.tenant_id', true)::BIGINT
            ELSE NULL
        END
        ELSE NULL
    END;
$$;


CREATE OR REPLACE FUNCTION ai_security.current_user_id()
RETURNS BIGINT
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = pg_catalog
AS
$$
    SELECT CASE
        WHEN pg_input_is_valid(
            NULLIF(current_setting('app.user_id', true), ''),
            'bigint'
        )
        THEN CASE
            WHEN current_setting('app.user_id', true)::BIGINT > 0
            THEN current_setting('app.user_id', true)::BIGINT
            ELSE NULL
        END
        ELSE NULL
    END;
$$;


REVOKE ALL ON FUNCTION
    ai_security.current_tenant_id()
FROM PUBLIC;

REVOKE ALL ON FUNCTION
    ai_security.current_user_id()
FROM PUBLIC;


GRANT EXECUTE ON FUNCTION
    ai_security.current_tenant_id()
TO
    ai_api_runtime,
    ai_execution_runtime,
    ai_maintenance_runtime;

GRANT EXECUTE ON FUNCTION
    ai_security.current_user_id()
TO
    ai_api_runtime,
    ai_execution_runtime,
    ai_maintenance_runtime;

COMMIT;
