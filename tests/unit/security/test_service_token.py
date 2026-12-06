from datetime import UTC, datetime
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from src.domain.research.identity import ResearchIdentity
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import UnauthenticatedError
from src.domain.security.identity import ServiceIdentity
from src.security.service_token import ServiceTokenValidator
from src.security.trusted_keys import (
    TrustedKeyRegistry,
    TrustedServiceKey,
)


@pytest.fixture
def backend_key():
    """Создаёт временный приватный ключ Backend."""
    return Ed25519PrivateKey.generate()


@pytest.fixture
def worker_key():
    """Создаёт временный приватный ключ Worker."""
    return Ed25519PrivateKey.generate()


@pytest.fixture
def validator(
    backend_key,
    worker_key,
):
    """Создаёт Validator с двумя доверенными ключами."""
    registry = TrustedKeyRegistry(
        [
            TrustedServiceKey(
                kid="backend-v1",
                identity=ServiceIdentity(
                    service_kind=ServiceKind.BACKEND,
                    subject="backend-service",
                ),
                public_key=backend_key.public_key(),
            ),
            TrustedServiceKey(
                kid="worker-v1",
                identity=ServiceIdentity(
                    service_kind=ServiceKind.AI_WORKER,
                    subject="worker-01",
                ),
                public_key=worker_key.public_key(),
            ),
        ]
    )

    return ServiceTokenValidator(registry)


def build_backend_payload():
    """Формирует корректные claims Backend."""
    now = int(datetime.now(UTC).timestamp())

    return {
        "iss": "backend_service",
        "sub": "backend-service",
        "aud": "ai_service",
        "iat": now,
        "nbf": now,
        "exp": now + 60,
        "jti": str(uuid4()),
        "tenant_id": "125",
        "user_id": "408",
    }


def build_worker_payload():
    """Формирует корректные claims Worker."""
    now = int(datetime.now(UTC).timestamp())

    return {
        "iss": "ai_worker_service",
        "sub": "worker-01",
        "aud": "ai_service",
        "iat": now,
        "nbf": now,
        "exp": now + 60,
        "jti": str(uuid4()),
        "worker_id": "worker-01",
    }


def sign_token(
    private_key,
    payload,
    *,
    kid="backend-v1",
):
    """Подписывает тестовый Service Token."""
    return jwt.encode(
        payload,
        private_key,
        algorithm="EdDSA",
        headers={
            "kid": kid,
            "typ": "JWT",
        },
    )


def test_valid_backend_token(
    validator,
    backend_key,
):
    """Аутентифицирует корректный Backend Token."""
    token = sign_token(
        backend_key,
        build_backend_payload(),
    )

    authenticated = validator.authenticate(token)

    assert authenticated.context.service.is_backend

    assert authenticated.context.research_identity == ResearchIdentity(
        tenant_id=125,
        user_id=408,
    )


def test_valid_worker_token(
    validator,
    worker_key,
):
    """Аутентифицирует корректный Worker Token."""
    token = sign_token(
        worker_key,
        build_worker_payload(),
        kid="worker-v1",
    )

    authenticated = validator.authenticate(token)

    assert authenticated.context.service.is_worker

    assert authenticated.context.worker_id == "worker-01"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("iss", "ai_worker_service"),
        ("sub", "foreign-service"),
        ("aud", "analytics_service"),
        ("aud", ["ai_service", "other_service"]),
        ("tenant_id", "0"),
        ("tenant_id", "-1"),
        ("tenant_id", "00125"),
        ("tenant_id", "9223372036854775808"),
        ("tenant_id", 125),
        ("user_id", ""),
        ("user_id", 408),
        ("jti", ""),
        ("jti", "00000000-0000-0000-0000-000000000000"),
        ("worker_id", "worker-01"),
        ("iat", True),
        ("nbf", False),
        ("exp", "9999999999"),
    ],
)
def test_invalid_backend_claims(
    validator,
    backend_key,
    field,
    value,
):
    """Отклоняет некорректные claims Backend."""
    payload = build_backend_payload()

    payload[field] = value

    token = sign_token(
        backend_key,
        payload,
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


@pytest.mark.parametrize(
    "field",
    [
        "iss",
        "sub",
        "aud",
        "iat",
        "nbf",
        "exp",
        "jti",
        "tenant_id",
        "user_id",
    ],
)
def test_missing_backend_claims(
    validator,
    backend_key,
    field,
):
    """Отклоняет токен без обязательных claims."""
    payload = build_backend_payload()

    del payload[field]

    token = sign_token(
        backend_key,
        payload,
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


def test_unknown_key(
    validator,
    backend_key,
):
    """Отклоняет неизвестный kid."""
    token = sign_token(
        backend_key,
        build_backend_payload(),
        kid="unknown-key",
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


def test_wrong_signing_key(
    validator,
):
    """Отклоняет подпись чужим приватным ключом."""
    foreign_key = Ed25519PrivateKey.generate()

    token = sign_token(
        foreign_key,
        build_backend_payload(),
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


def test_wrong_signing_algorithm(
    validator,
):
    """Отклоняет неподдерживаемый алгоритм подписи."""
    token = jwt.encode(
        build_backend_payload(),
        "a" * 32,
        algorithm="HS256",
        headers={
            "kid": "backend-v1",
        },
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


def test_unsigned_token(
    validator,
):
    """Отклоняет токен без криптографической подписи."""
    token = jwt.encode(
        build_backend_payload(),
        key="",
        algorithm="none",
        headers={
            "kid": "backend-v1",
        },
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


def test_expired_token(
    validator,
    backend_key,
):
    """Отклоняет просроченный токен."""
    payload = build_backend_payload()

    now = int(datetime.now(UTC).timestamp())

    payload["iat"] = now - 120

    payload["nbf"] = now - 120

    payload["exp"] = now - 60

    token = sign_token(
        backend_key,
        payload,
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


def test_token_lifetime_exceeded(
    validator,
    backend_key,
):
    """Отклоняет токен с чрезмерным сроком действия."""
    payload = build_backend_payload()

    payload["exp"] = payload["iat"] + 3600

    token = sign_token(
        backend_key,
        payload,
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


def test_future_token(
    validator,
    backend_key,
):
    """Отклоняет токен, который ещё не начал действовать."""
    payload = build_backend_payload()

    payload["iat"] += 120

    payload["nbf"] += 120

    payload["exp"] += 120

    token = sign_token(
        backend_key,
        payload,
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


def test_worker_cannot_impersonate_backend(
    validator,
    worker_key,
):
    """Отклоняет Backend claims, подписанные Worker."""
    token = sign_token(
        worker_key,
        build_backend_payload(),
        kid="worker-v1",
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


def test_worker_cannot_impersonate_another_worker(
    validator,
    worker_key,
):
    """Отклоняет подмену подтверждённого Worker ID."""
    payload = build_worker_payload()

    payload["worker_id"] = "worker-02"

    token = sign_token(
        worker_key,
        payload,
        kid="worker-v1",
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


def test_worker_cannot_provide_user_identity(
    validator,
    worker_key,
):
    """Отклоняет пользовательские claims Worker."""
    payload = build_worker_payload()

    payload["tenant_id"] = "125"

    payload["user_id"] = "408"

    token = sign_token(
        worker_key,
        payload,
        kid="worker-v1",
    )

    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)


@pytest.mark.parametrize(
    "token",
    [
        "",
        "invalid",
        "a.b.c",
        "a" * 4097,
        None,
        125,
    ],
)
def test_malformed_tokens(
    validator,
    token,
):
    """Отклоняет некорректные Service Tokens."""
    with pytest.raises(UnauthenticatedError):
        validator.authenticate(token)
