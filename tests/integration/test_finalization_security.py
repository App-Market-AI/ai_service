import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration import test_transactional_finalization as fixtures

# Регистрируем общие fixtures транзакционной финализации.
finalization_database = fixtures.finalization_database
finalization_claim_pool = fixtures.finalization_claim_pool
finalization_session_factory = fixtures.finalization_session_factory
claimed_research = fixtures.claimed_research


pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_FINALIZATION_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


async def initialize_security_context(
    session,
    assignment,
):
    """Устанавливает контекст текущего поколения исследования."""
    await session.execute(
        text(
            """
            SELECT
                set_config('app.tenant_id', :tenant_id, true),
                set_config('app.worker_id', :worker_id, true),
                set_config('app.run_id', :run_id, true),
                set_config('app.fence', :fence, true),
                set_config(
                    'app.finalization_request_id',
                    :request_id,
                    true
                )
            """,
        ),
        {
            "tenant_id": str(assignment.tenant_id),
            "worker_id": assignment.worker_id,
            "run_id": str(assignment.run_id),
            "fence": str(assignment.fence),
            "request_id": str(uuid4()),
        },
    )


async def test_finalization_uses_restricted_database_role(
    finalization_session_factory,
):
    """Подтверждает подключение ограниченной runtime-роли."""
    async with finalization_session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT
                    session_user,
                    current_user,
                    current_setting('row_security')
                """,
            ),
        )

        assert tuple(result.one()) == (
            "ai_finalization",
            "ai_finalization",
            "on",
        )


@pytest.mark.parametrize(
    ("column_name", "value"),
    [
        ("budget_spent_usd", 0),
        ("budget_reserved_usd", 0),
        ("budget_unknown_usd", 0),
        ("tokens_in", 0),
        ("tokens_out", 0),
        ("llm_calls", 0),
        ("fence", 999),
    ],
)
async def test_finalization_cannot_modify_protected_columns(
    finalization_session_factory,
    claimed_research,
    column_name,
    value,
):
    """Запрещает изменение учёта ресурсов и поколения."""
    async with finalization_session_factory() as session:
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await initialize_security_context(
                    session,
                    claimed_research,
                )

                await session.execute(
                    text(
                        f"""
                        UPDATE public.ai_research_runs
                        SET {column_name} = :value
                        WHERE run_id = :run_id
                        """,
                    ),
                    {
                        "value": value,
                        "run_id": claimed_research.run_id,
                    },
                )

        assert captured.value.orig.sqlstate == "42501"


async def test_finalization_cannot_extend_lease(
    finalization_session_factory,
    claimed_research,
):
    """Запрещает роли финализации продлевать Lease."""
    async with finalization_session_factory() as session:
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await initialize_security_context(
                    session,
                    claimed_research,
                )

                await session.execute(
                    text(
                        """
                        UPDATE public.ai_run_leases
                        SET lease_until =
                            lease_until + INTERVAL '1 minute'
                        WHERE run_id = :run_id
                        """,
                    ),
                    {
                        "run_id": claimed_research.run_id,
                    },
                )

        assert captured.value.orig.sqlstate == "42501"


async def test_finalization_cannot_delete_running_lease(
    finalization_session_factory,
    claimed_research,
):
    """Не позволяет удалить Lease незавершённого исследования."""
    async with finalization_session_factory() as session, session.begin():
        await initialize_security_context(
            session,
            claimed_research,
        )

        result = await session.execute(
            text(
                """
                DELETE FROM public.ai_run_leases
                WHERE run_id = :run_id
                RETURNING run_id
                """,
            ),
            {
                "run_id": claimed_research.run_id,
            },
        )

        assert result.first() is None


async def test_finalization_cannot_release_running_capacity(
    finalization_session_factory,
    claimed_research,
):
    """Запрещает освобождение активного слота RUNNING Research."""
    async with finalization_session_factory() as session:
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await initialize_security_context(
                    session,
                    claimed_research,
                )

                await session.execute(
                    text(
                        """
                        UPDATE public.ai_tenant_capacity
                        SET active_runs = active_runs - 1
                        WHERE tenant_id = :tenant_id
                        """,
                    ),
                    {
                        "tenant_id": claimed_research.tenant_id,
                    },
                )

        assert captured.value.orig.sqlstate == "42501"
