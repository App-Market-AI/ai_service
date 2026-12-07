import os
from datetime import timedelta

import pytest
from sqlalchemy import (
    DateTime,
    Text,
    column,
    delete,
    func,
    insert,
    select,
    table,
    update,
)
from sqlalchemy.exc import DBAPIError

from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
)
from tests.helpers.finalization import (
    build_complete,
    read_research_state,
)
from tests.integration import (
    test_transactional_finalization as fixtures,
)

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


FINALIZATION_GUARD = table(
    "ai_finalization_guard",
    column("run_id"),
    column("worker_id", Text),
    column("created_at", DateTime(timezone=True)),
    schema="public",
)


async def initialize_context(
    session,
    command,
):
    """Устанавливает локальный контекст команды."""
    context = command.context

    await session.execute(
        select(
            func.set_config(
                "app.tenant_id",
                str(context.tenant_id),
                True,
            ),
            func.set_config(
                "app.worker_id",
                context.worker_id,
                True,
            ),
            func.set_config(
                "app.run_id",
                str(context.run_id),
                True,
            ),
            func.set_config(
                "app.fence",
                str(context.fence),
                True,
            ),
            func.set_config(
                "app.finalization_request_id",
                str(context.finalization_request_id),
                True,
            ),
        ),
    )


def create_command(assignment):
    """Создаёт команду для назначенного исследования."""
    return build_complete(
        run_id=assignment.run_id,
        tenant_id=assignment.tenant_id,
        worker_id=assignment.worker_id,
        fence=assignment.fence,
    )


async def apply_terminal_transition(
    session,
    command,
):
    """Применяет только терминальный переход исследования."""
    database_now = await session.scalar(
        select(func.clock_timestamp()),
    )

    query = (
        update(AiResearchRun)
        .where(
            AiResearchRun.run_id == command.context.run_id,
            AiResearchRun.fence == command.context.fence,
            AiResearchRun.status == "running",
        )
        .values(
            status="succeeded",
            result_kind="full",
            error_code=None,
            finished_at=database_now,
            expires_at=database_now + timedelta(days=30),
            event_seq=AiResearchRun.event_seq + 1,
        )
        .returning(AiResearchRun.run_id)
    )

    updated = await session.scalar(query)

    assert updated == command.context.run_id


async def test_partial_terminal_transition_cannot_commit(
    finalization_database,
    finalization_session_factory,
    claimed_research,
):
    """Откатывает терминальный переход без остальных операций."""
    _, admin, _, _ = finalization_database

    command = create_command(
        claimed_research,
    )

    before = await read_research_state(
        admin,
        run_id=command.context.run_id,
    )

    async with finalization_session_factory() as session:
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await initialize_context(
                    session,
                    command,
                )

                await apply_terminal_transition(
                    session,
                    command,
                )

                # Ошибка должна возникнуть при COMMIT.

        assert captured.value.orig.sqlstate == "42501"

    after = await read_research_state(
        admin,
        run_id=command.context.run_id,
    )

    assert after == before


@pytest.mark.parametrize(
    "operation",
    [
        "select",
        "insert",
        "update",
        "delete",
    ],
)
async def test_finalization_guard_has_no_direct_access(
    finalization_session_factory,
    claimed_research,
    operation,
):
    """Запрещает runtime-роли изменять журнал атомарности."""
    command = create_command(
        claimed_research,
    )

    match operation:
        case "select":
            query = select(
                FINALIZATION_GUARD.c.run_id,
            )

        case "insert":
            query = insert(
                FINALIZATION_GUARD,
            ).values(
                run_id=command.context.run_id,
                worker_id=command.context.worker_id,
            )

        case "update":
            query = update(
                FINALIZATION_GUARD,
            ).values(
                worker_id="foreign-worker",
            )

        case "delete":
            query = delete(
                FINALIZATION_GUARD,
            )

        case _:
            raise ValueError(
                "Unsupported operation",
            )

    async with finalization_session_factory() as session:
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await initialize_context(
                    session,
                    command,
                )

                await session.execute(query)

        assert captured.value.orig.sqlstate == "42501"


async def test_finalization_cannot_forge_atomicity_flag(
    finalization_session_factory,
    claimed_research,
):
    """Не позволяет GUC-флагам заменить защищённый журнал."""
    command = create_command(
        claimed_research,
    )

    async with finalization_session_factory() as session:
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await initialize_context(
                    session,
                    command,
                )

                await apply_terminal_transition(
                    session,
                    command,
                )

                await session.execute(
                    select(
                        func.set_config(
                            "app.tenant_capacity_released",
                            "true",
                            True,
                        ),
                        func.set_config(
                            "app.shard_capacity_released",
                            "true",
                            True,
                        ),
                        func.set_config(
                            "app.receipt_completed",
                            "true",
                            True,
                        ),
                    ),
                )

        assert captured.value.orig.sqlstate == "42501"


async def test_finalization_role_cannot_trust_foreign_transaction(
    finalization_session_factory,
    claimed_research,
):
    """Не позволяет подменять идентификатор текущей транзакции."""
    command = create_command(
        claimed_research,
    )

    async with finalization_session_factory() as session:
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await initialize_context(
                    session,
                    command,
                )

                await session.execute(
                    select(
                        func.set_config(
                            "app.transaction_id",
                            "12345",
                            True,
                        ),
                    ),
                )

                await apply_terminal_transition(
                    session,
                    command,
                )

        assert captured.value.orig.sqlstate == "42501"
