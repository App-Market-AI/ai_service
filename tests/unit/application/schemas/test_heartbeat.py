from uuid import UUID, uuid4

import pytest

from src.application.schemas.heartbeat import (
    HeartbeatBatchDTO,
    HeartbeatItemDTO,
)


def build_item() -> HeartbeatItemDTO:
    """Создаёт валидный элемент Heartbeat."""
    return HeartbeatItemDTO(
        run_id=uuid4(),
        tenant_id=125,
        fence=1,
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"run_id": UUID(int=0)},
        {"run_id": None},
        {"tenant_id": 0},
        {"tenant_id": -1},
        {"tenant_id": True},
        {"tenant_id": 2**63},
        {"fence": 0},
        {"fence": -1},
        {"fence": True},
        {"fence": 2**63},
    ],
)
def test_invalid_heartbeat_item(overrides):
    """Отклоняет некорректные идентификаторы владения."""
    arguments = {
        "run_id": uuid4(),
        "tenant_id": 125,
        "fence": 1,
    }

    arguments.update(overrides)

    with pytest.raises(ValueError):
        HeartbeatItemDTO(**arguments)


@pytest.mark.parametrize(
    "worker_id",
    [
        "",
        " ",
        "worker\n01",
        "worker 01",
        "a" * 129,
        None,
    ],
)
def test_invalid_heartbeat_worker(worker_id):
    """Отклоняет некорректный идентификатор Worker."""
    with pytest.raises(ValueError):
        HeartbeatBatchDTO(
            worker_id=worker_id,
            items=(build_item(),),
        )


def test_heartbeat_rejects_empty_batch():
    """Запрещает пустую команду Heartbeat."""
    with pytest.raises(ValueError):
        HeartbeatBatchDTO(
            worker_id="worker-01",
            items=(),
        )


def test_heartbeat_rejects_duplicate_run():
    """Запрещает дублирование исследования внутри batch."""
    item = build_item()

    with pytest.raises(ValueError):
        HeartbeatBatchDTO(
            worker_id="worker-01",
            items=(item, item),
        )


def test_heartbeat_rejects_oversized_batch():
    """Защищает Control Plane от чрезмерного batch."""
    with pytest.raises(ValueError):
        HeartbeatBatchDTO(
            worker_id="worker-01",
            items=tuple(build_item() for _ in range(101)),
        )


def test_heartbeat_accepts_maximum_batch():
    """Принимает максимально допустимый batch."""
    request = HeartbeatBatchDTO(
        worker_id="worker-01",
        items=tuple(build_item() for _ in range(100)),
    )

    assert len(request.items) == 100
