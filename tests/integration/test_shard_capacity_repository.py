import asyncio
import os

import pytest
import pytest_asyncio
from sqlalchemy import URL, select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.domain.research.capacity import (
    CapacityLimitError,
    CapacityLimits,
    CapacityOperation,
)
from src.domain.research.persistence_errors import (
    ResearchLockRequiredError,
)
from src.domain.tenant.shard_capacity import (
    ShardID,
)
from src.infrastructure.postgres.models import (
    AiCapacityShard,
    AiTenantCapacity,
)
from src.infrastructure.postgres.repositories.capacity import (
    CapacityRepository,
)
from tests.helpers.postgres_migrations import (
    V3_05_REVISION,
    postgres_config,
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_SHARD_CAPACITY_REPOSITORY_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


TENANT_LIMITS = CapacityLimits(
    max_active=5,
    max_pending_admission=20,
    max_outstanding=25,
)


@pytest_asyncio.fixture
async def shard_session_factory(
    migration_database,
):
    """Создаёт Session Factory для актуальной capacity schema."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    config = postgres_config()

    url = URL.create(
        drivername="postgresql+asyncpg",
        username=config["user"],
        password=config["password"],
        host=config["host"],
        port=config["port"],
        database=migration_database,
    )

    engine = create_async_engine(
        url,
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,
        hide_parameters=True,
    )

    factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    try:
        yield factory

    finally:
        await engine.dispose()


async def get_shard_counters(
    session_factory,
    shard_id: int,
) -> tuple[int, int]:
    """Получает актуальные counters указанного shard."""
    async with session_factory() as session:
        result = await session.execute(
            select(
                AiCapacityShard.pending_runs,
                AiCapacityShard.active_runs,
            ).where(
                AiCapacityShard.shard_id == shard_id,
            )
        )

        row = result.one()

        return row.pending_runs, row.active_runs


async def get_tenant_counters(
    session_factory,
    tenant_id: int,
) -> tuple[int, int]:
    """Получает актуальные counters tenant."""
    async with session_factory() as session:
        result = await session.execute(
            select(
                AiTenantCapacity.pending_runs,
                AiTenantCapacity.active_runs,
            ).where(
                AiTenantCapacity.tenant_id == tenant_id,
            )
        )

        row = result.one()

        return row.pending_runs, row.active_runs


async def test_reserve_updates_shard_and_tenant(
    shard_session_factory,
):
    """Резервирует capacity в соответствующем shard."""
    async with shard_session_factory() as session, session.begin():
        repository = CapacityRepository(
            session,
        )

        result = await repository.reserve(
            tenant_id=125,
            limits=TENANT_LIMITS,
        )

        assert result.shard.shard_id == ShardID(5)

        assert result.shard.pending_runs == 1

        assert result.tenant.capacity.pending_runs == 1

    assert await get_shard_counters(
        shard_session_factory,
        5,
    ) == (1, 0)

    assert await get_shard_counters(
        shard_session_factory,
        6,
    ) == (0, 0)

    assert await get_tenant_counters(
        shard_session_factory,
        125,
    ) == (1, 0)


async def test_tenants_share_shard_capacity(
    shard_session_factory,
):
    """Агрегирует counters tenants одного shard."""
    for tenant_id in (125, 133):
        async with shard_session_factory() as session, session.begin():
            repository = CapacityRepository(
                session,
            )

            await repository.reserve(
                tenant_id=tenant_id,
                limits=TENANT_LIMITS,
            )

    assert await get_shard_counters(
        shard_session_factory,
        5,
    ) == (2, 0)

    assert await get_tenant_counters(
        shard_session_factory,
        125,
    ) == (1, 0)

    assert await get_tenant_counters(
        shard_session_factory,
        133,
    ) == (1, 0)


async def test_tenants_use_independent_shards(
    shard_session_factory,
):
    """Изменяет counters только соответствующих шардов."""
    for tenant_id in (125, 126):
        async with shard_session_factory() as session, session.begin():
            repository = CapacityRepository(
                session,
            )

            await repository.reserve(
                tenant_id=tenant_id,
                limits=TENANT_LIMITS,
            )

    assert await get_shard_counters(
        shard_session_factory,
        5,
    ) == (1, 0)

    assert await get_shard_counters(
        shard_session_factory,
        6,
    ) == (1, 0)


async def test_shard_capacity_lifecycle(
    shard_session_factory,
):
    """Проверяет admission, claim, recovery и release."""
    async with shard_session_factory() as session, session.begin():
        repository = CapacityRepository(
            session,
        )

        await repository.reserve(
            tenant_id=125,
            limits=TENANT_LIMITS,
        )

        claimed = await repository.change(
            tenant_id=125,
            operation=CapacityOperation.CLAIM,
        )

        assert claimed.shard.pending_runs == 0

        assert claimed.shard.active_runs == 1

        recovered = await repository.change(
            tenant_id=125,
            operation=CapacityOperation.REQUEUE,
        )

        assert recovered.shard.pending_runs == 1

        assert recovered.shard.active_runs == 0

        await repository.change(
            tenant_id=125,
            operation=CapacityOperation.CLAIM,
        )

        released = await repository.change(
            tenant_id=125,
            operation=CapacityOperation.RELEASE_ACTIVE,
        )

        assert released.shard.pending_runs == 0

        assert released.shard.active_runs == 0

    assert await get_shard_counters(
        shard_session_factory,
        5,
    ) == (0, 0)

    assert await get_tenant_counters(
        shard_session_factory,
        125,
    ) == (0, 0)


async def test_capacity_rollback(
    shard_session_factory,
):
    """Откатывает shard и tenant counters вместе."""
    async with shard_session_factory() as session:
        await session.begin()

        repository = CapacityRepository(
            session,
        )

        await repository.reserve(
            tenant_id=125,
            limits=TENANT_LIMITS,
        )

        await session.rollback()

    assert await get_shard_counters(
        shard_session_factory,
        5,
    ) == (0, 0)

    async with shard_session_factory() as session:
        result = await session.execute(
            select(AiTenantCapacity).where(
                AiTenantCapacity.tenant_id == 125,
            )
        )

        assert result.scalar_one_or_none() is None


async def test_tenant_admission_limit(
    shard_session_factory,
):
    """Не превышает индивидуальный pending threshold."""
    async with shard_session_factory() as session, session.begin():
        repository = CapacityRepository(
            session,
        )

        for _ in range(20):
            await repository.reserve(
                tenant_id=125,
                limits=TENANT_LIMITS,
            )

    async with shard_session_factory() as session, session.begin():
        repository = CapacityRepository(
            session,
        )

        with pytest.raises(
            CapacityLimitError,
        ):
            await repository.reserve(
                tenant_id=125,
                limits=TENANT_LIMITS,
            )

    assert await get_shard_counters(
        shard_session_factory,
        5,
    ) == (20, 0)

    assert await get_tenant_counters(
        shard_session_factory,
        125,
    ) == (20, 0)


async def test_disabled_tenant_cannot_reserve(
    shard_session_factory,
):
    """Запрещает admission заблокированного tenant."""
    from src.domain.tenant.admission_policy import (
        TenantAdmissionDisabledError,
    )

    async with shard_session_factory() as session, session.begin():
        repository = CapacityRepository(
            session,
        )

        await repository.set_admission_enabled(
            tenant_id=125,
            enabled=False,
            initial_limits=TENANT_LIMITS,
        )

    async with shard_session_factory() as session, session.begin():
        repository = CapacityRepository(
            session,
        )

        with pytest.raises(
            TenantAdmissionDisabledError,
        ):
            await repository.reserve(
                tenant_id=125,
                limits=TENANT_LIMITS,
            )

    assert await get_shard_counters(
        shard_session_factory,
        5,
    ) == (0, 0)

    assert await get_tenant_counters(
        shard_session_factory,
        125,
    ) == (0, 0)


async def test_rejects_stale_capacity_handle(
    shard_session_factory,
):
    """Запрещает использование handle прошлой транзакции."""
    async with shard_session_factory() as session:
        repository = CapacityRepository(
            session,
        )

        async with session.begin():
            locked = await repository.lock_pair(
                tenant_id=125,
                initial_limits=TENANT_LIMITS,
            )

        async with session.begin():
            with pytest.raises(
                ResearchLockRequiredError,
            ):
                await repository.apply(
                    locked,
                    CapacityOperation.ADMIT,
                )


async def test_rejects_foreign_repository_handle(
    shard_session_factory,
):
    """Запрещает использование чужого lock handle."""
    async with shard_session_factory() as session, session.begin():
        first = CapacityRepository(
            session,
        )

        second = CapacityRepository(
            session,
        )

        locked = await first.lock_pair(
            tenant_id=125,
            initial_limits=TENANT_LIMITS,
        )

        with pytest.raises(
            ResearchLockRequiredError,
        ):
            await second.apply(
                locked,
                CapacityOperation.ADMIT,
            )


async def test_different_shards_do_not_block_each_other(
    shard_session_factory,
):
    """Проверяет независимое выполнение разных shard transactions."""
    async with shard_session_factory() as first_session, first_session.begin():
        first_repository = CapacityRepository(
            first_session,
        )

        await first_repository.lock_admission(
            tenant_id=125,
        )

        # Shard 5 остаётся заблокированным.
        async def reserve_other_shard() -> None:
            async with shard_session_factory() as session, session.begin():
                repository = CapacityRepository(
                    session,
                )

                await repository.reserve(
                    tenant_id=126,
                    limits=TENANT_LIMITS,
                )

        await asyncio.wait_for(
            reserve_other_shard(),
            timeout=3,
        )

        assert await get_shard_counters(
            shard_session_factory,
            6,
        ) == (1, 0)

    assert await get_shard_counters(
        shard_session_factory,
        5,
    ) == (0, 0)


async def test_same_shard_lock_is_serialized(
    shard_session_factory,
):
    """Проверяет конкурентную блокировку одного shard."""
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    async with shard_session_factory() as first_session, first_session.begin():
        first_repository = CapacityRepository(
            first_session,
        )

        await first_repository.lock_admission(
            tenant_id=125,
        )

        async with shard_session_factory() as second_session:
            await second_session.begin()

            try:
                await second_session.execute(text("SET LOCAL lock_timeout = '200ms'"))

                second_repository = CapacityRepository(
                    second_session,
                )

                with pytest.raises(
                    DBAPIError,
                ) as error:
                    await second_repository.lock_admission(
                        tenant_id=133,
                    )

                assert (
                    getattr(
                        error.value.orig,
                        "sqlstate",
                        None,
                    )
                    == "55P03"
                )

            finally:
                await second_session.rollback()


async def test_concurrent_admission_respects_tenant_limit(
    shard_session_factory,
):
    """Не превышает tenant capacity при конкурентных запросах."""

    async def reserve_one() -> bool:
        async with shard_session_factory() as session:
            try:
                async with session.begin():
                    repository = CapacityRepository(
                        session,
                    )

                    await repository.reserve(
                        tenant_id=125,
                        limits=TENANT_LIMITS,
                    )

            except CapacityLimitError:
                return False

            return True

    results = await asyncio.wait_for(
        asyncio.gather(*[reserve_one() for _ in range(30)]),
        timeout=15,
    )

    assert sum(results) == 20

    assert results.count(False) == 10

    assert await get_shard_counters(
        shard_session_factory,
        5,
    ) == (20, 0)

    assert await get_tenant_counters(
        shard_session_factory,
        125,
    ) == (20, 0)
