from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from src.domain.research.lease import (
    FencingToken,
    ResearchLease,
    WorkerLease,
)
from src.domain.research.models import (
    ResearchLease as LegacyResearchLease,
)
from src.domain.research.validation import MAX_INT64

NOW = datetime(
    2026,
    12,
    6,
    0,
    0,
    tzinfo=UTC,
)


@pytest.fixture
def lease():
    """Создаёт действующий Worker Lease."""
    return ResearchLease(
        worker_id="worker-01",
        fence=1,
        expires_at=(NOW + timedelta(seconds=60)),
    )


def test_initial_fencing_token():
    """Проверяет начальное значение токена."""
    token = FencingToken()

    assert token.value == 0
    assert token.is_assigned is False


def test_next_fencing_token():
    """Проверяет монотонное увеличение токена."""
    initial = FencingToken()

    first = initial.next()
    second = first.next()

    assert initial.value == 0
    assert first.value == 1
    assert second.value == 2
    assert second.is_assigned is True


@pytest.mark.parametrize(
    "value",
    [
        -1,
        True,
        False,
        1.5,
        "1",
        MAX_INT64 + 1,
    ],
)
def test_invalid_fencing_token(value):
    """Запрещает недопустимые fencing tokens."""
    with pytest.raises(ValueError):
        FencingToken(value)


def test_fencing_token_overflow():
    """Запрещает выход за пределы BIGINT."""
    token = FencingToken(
        MAX_INT64,
    )

    with pytest.raises(OverflowError):
        token.next()


def test_lease_backward_compatibility():
    """Проверяет совместимость прежних импортов."""
    assert ResearchLease is WorkerLease

    assert ResearchLease is LegacyResearchLease


def test_lease_is_active(lease):
    """Проверяет действующий Lease."""
    assert lease.is_active(NOW)


def test_lease_active_before_expiration(lease):
    """Разрешает Lease до наступления срока истечения."""
    assert lease.is_active(lease.expires_at - timedelta(microseconds=1))


def test_lease_expiration_boundary(lease):
    """Отклоняет Lease на точной границе истечения."""
    assert not lease.is_active(
        lease.expires_at,
    )


def test_expired_lease(lease):
    """Отклоняет истёкший Lease."""
    assert not lease.is_active(lease.expires_at + timedelta(seconds=1))


def test_lease_ownership(lease):
    """Проверяет соответствие Worker и fence."""
    assert lease.belongs_to(
        worker_id="worker-01",
        fence=1,
    )


def test_wrong_worker(lease):
    """Отклоняет другого Worker."""
    assert not lease.belongs_to(
        worker_id="worker-02",
        fence=1,
    )


def test_stale_fence(lease):
    """Отклоняет устаревший fencing token."""
    current = replace(
        lease,
        fence=2,
    )

    assert not current.belongs_to(
        worker_id="worker-01",
        fence=1,
    )


def test_lease_requires_assigned_fence(lease):
    """Запрещает Lease с нулевым токеном."""
    with pytest.raises(ValueError):
        replace(
            lease,
            fence=0,
        )


@pytest.mark.parametrize(
    "worker_id",
    [
        "",
        " ",
        "\x00",
        "x" * 129,
    ],
)
def test_invalid_worker_id(
    lease,
    worker_id,
):
    """Запрещает некорректный Worker ID."""
    with pytest.raises(ValueError):
        replace(
            lease,
            worker_id=worker_id,
        )


def test_lease_requires_timezone(lease):
    """Запрещает Lease без timezone."""
    with pytest.raises(ValueError):
        replace(
            lease,
            expires_at=NOW.replace(
                tzinfo=None,
            ),
        )


def test_lease_check_requires_timezone(lease):
    """Запрещает проверку времени без timezone."""
    with pytest.raises(ValueError):
        lease.is_active(
            NOW.replace(
                tzinfo=None,
            ),
        )


def test_lease_fencing_token(lease):
    """Возвращает типизированный fencing token."""
    assert lease.fencing_token == FencingToken(1)
