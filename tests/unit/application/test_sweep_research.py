from unittest.mock import AsyncMock

import pytest

from src.application.schemas.maintenance import (
    MaintenanceBatchResult,
)
from src.application.use_cases.sweep_research import (
    SweepResearchUseCase,
)


@pytest.mark.asyncio
async def test_sweep_delegates_to_repository():
    """Передаёт валидированный batch size в Repository."""
    expected = MaintenanceBatchResult(
        scanned=10,
        cancelled=2,
        deadline_exceeded=3,
        worker_lost=1,
        skipped=4,
    )

    repository = AsyncMock()

    repository.sweep.return_value = expected

    service = SweepResearchUseCase(
        repository=repository,
    )

    result = await service.execute(
        batch_size=100,
    )

    assert result == expected

    assert result.finalized == 6

    repository.sweep.assert_awaited_once_with(
        batch_size=100,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "batch_size",
    [
        -1,
        0,
        1001,
        True,
        1.5,
        "100",
    ],
)
async def test_sweep_rejects_invalid_batch_size(
    batch_size,
):
    """Не отправляет некорректные параметры в Repository."""
    repository = AsyncMock()

    service = SweepResearchUseCase(
        repository=repository,
    )

    with pytest.raises(
        ValueError,
        match="Maintenance batch size",
    ):
        await service.execute(
            batch_size=batch_size,
        )

    repository.sweep.assert_not_awaited()
