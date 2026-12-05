from dataclasses import FrozenInstanceError
from uuid import UUID, uuid4

import pytest

from src.domain.research.identity import (
    MAX_BIGINT,
    InvalidIdentityError,
    ResearchIdentity,
    parse_identity_id,
    parse_identity_uuid,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1", 1),
        ("125", 125),
        ("408", 408),
        ("1000000000", 1_000_000_000),
        (str(MAX_BIGINT), MAX_BIGINT),
    ],
)
def test_valid_identity_id(
    value: str,
    expected: int,
) -> None:
    """Проверяет корректные BIGINT идентификаторы."""
    assert parse_identity_id(value, "tenant_id") == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "0",
        "-1",
        "+1",
        "01",
        "00125",
        " 125",
        "125 ",
        "1.5",
        "1e3",
        "abc",
        "tenant-125",
        "１２５",
        "1_000",
        "\n125",
        "125\n",
        str(MAX_BIGINT + 1),
        "9" * 1000,
    ],
)
def test_invalid_identity_id(
    value: str,
) -> None:
    """Проверяет отклонение некорректных идентификаторов."""
    with pytest.raises(InvalidIdentityError) as exc:
        parse_identity_id(
            value,
            "tenant_id",
        )

    assert exc.value.field_name == "tenant_id"


def test_research_identity_from_wire() -> None:
    """Проверяет создание identity из protobuf-полей."""
    identity = ResearchIdentity.from_wire(
        tenant_id="125",
        user_id="408",
    )

    assert identity.tenant_id == 125

    assert identity.user_id == 408


def test_research_identity_is_immutable() -> None:
    """Проверяет неизменяемость доменной identity."""
    identity = ResearchIdentity(
        tenant_id=125,
        user_id=408,
    )

    with pytest.raises(FrozenInstanceError):
        identity.tenant_id = 999


@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        (0, 408),
        (-1, 408),
        (MAX_BIGINT + 1, 408),
        (125, 0),
        (125, -1),
        (125, MAX_BIGINT + 1),
        (True, 408),
        (125, True),
    ],
)
def test_invalid_direct_identity_creation(
    tenant_id: int,
    user_id: int,
) -> None:
    """Проверяет инварианты при прямом создании identity."""
    with pytest.raises(InvalidIdentityError):
        ResearchIdentity(
            tenant_id=tenant_id,
            user_id=user_id,
        )


def test_invalid_tenant_identity() -> None:
    """Проверяет ошибку некорректного tenant."""
    with pytest.raises(InvalidIdentityError) as exc:
        ResearchIdentity.from_wire(
            tenant_id="invalid",
            user_id="408",
        )

    assert exc.value.field_name == "tenant_id"


def test_invalid_user_identity() -> None:
    """Проверяет ошибку некорректного пользователя."""
    with pytest.raises(InvalidIdentityError) as exc:
        ResearchIdentity.from_wire(
            tenant_id="125",
            user_id="invalid",
        )

    assert exc.value.field_name == "user_id"


def test_valid_uuid() -> None:
    """Проверяет корректный UUID."""
    identifier = uuid4()

    assert (
        parse_identity_uuid(
            str(identifier),
            "request_id",
        )
        == identifier
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "invalid",
        "123",
        "550e8400e29b41d4a716446655440000",
        "550E8400-E29B-41D4-A716-446655440000",
        "{550e8400-e29b-41d4-a716-446655440000}",
        "00000000-0000-0000-0000-000000000000",
        " " + str(uuid4()),
        "a" * 1000,
    ],
)
def test_invalid_uuid(
    value: str,
) -> None:
    """Проверяет отклонение некорректного UUID."""
    with pytest.raises(InvalidIdentityError) as exc:
        parse_identity_uuid(
            value,
            "request_id",
        )

    assert exc.value.field_name == "request_id"


def test_nil_uuid_is_rejected() -> None:
    """Проверяет запрет нулевого UUID."""
    with pytest.raises(InvalidIdentityError):
        parse_identity_uuid(
            str(UUID(int=0)),
            "run_id",
        )
