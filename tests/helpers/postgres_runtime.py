from secrets import token_hex

from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)


async def create_runtime_passwords(
    connection,
) -> dict[PostgresRuntimeRole, str]:
    """Назначает временные пароли изолированным тестовым ролям."""
    passwords = {}

    for role in PostgresRuntimeRole:
        password = token_hex(32)

        statement = await connection.fetchval(
            """
            SELECT format(
                'ALTER ROLE %I PASSWORD %L',
                $1::TEXT,
                $2::TEXT
            )
            """,
            role.value,
            password,
        )

        await connection.execute(statement)

        passwords[role] = password

    return passwords


async def clear_runtime_passwords(connection) -> None:
    """Удаляет временные credentials тестовых пользователей."""
    for role in PostgresRuntimeRole:
        statement = await connection.fetchval(
            """
            SELECT format(
                'ALTER ROLE %I PASSWORD NULL',
                $1::TEXT
            )
            """,
            role.value,
        )

        await connection.execute(statement)
