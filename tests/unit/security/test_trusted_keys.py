import json

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)
from cryptography.hazmat.primitives.asymmetric.rsa import (
    generate_private_key,
)

from src.domain.security.enums import ServiceKind
from src.security.service_token import ServiceTokenValidator
from src.security.trusted_keys import TrustedKeyRegistry
from tests.helpers.service_authentication import (
    create_service_credentials,
)


@pytest.fixture
def credentials(tmp_path):
    """Создаёт временные credentials."""
    return create_service_credentials(tmp_path)


def test_load_trusted_keys_from_file(credentials):
    """Загружает доверенные ключи Backend и Worker."""
    registry = TrustedKeyRegistry.from_file(
        credentials.registry_path,
    )

    backend = registry.get("backend-v1")
    worker = registry.get("worker-v1")

    assert backend is not None
    assert worker is not None

    assert backend.identity.service_kind == ServiceKind.BACKEND
    assert worker.identity.service_kind == ServiceKind.AI_WORKER

    assert backend.identity.subject == "backend-service"
    assert worker.identity.subject == "worker-01"


def test_unknown_trusted_key(credentials):
    """Не возвращает незарегистрированные ключи."""
    registry = TrustedKeyRegistry.from_file(
        credentials.registry_path,
    )

    assert registry.get("unknown-key") is None


def test_empty_trusted_key_registry(credentials):
    """Запрещает запуск с пустым реестром ключей."""
    credentials.registry_path.write_text(
        "[]",
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Trusted key registry is empty",
    ):
        TrustedKeyRegistry.from_file(
            credentials.registry_path,
        )


def test_duplicate_key_identifier(credentials):
    """Отклоняет повторяющийся идентификатор ключа."""
    records = json.loads(
        credentials.registry_path.read_text(
            encoding="utf-8",
        )
    )

    records.append(records[0])

    credentials.registry_path.write_text(
        json.dumps(records),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Duplicate trusted key identifier",
    ):
        TrustedKeyRegistry.from_file(
            credentials.registry_path,
        )


def test_missing_public_key_file(credentials):
    """Отклоняет конфигурацию с отсутствующим ключом."""
    records = json.loads(
        credentials.registry_path.read_text(
            encoding="utf-8",
        )
    )

    records[0]["public_key_path"] = "missing.pem"

    credentials.registry_path.write_text(
        json.dumps(records),
        encoding="utf-8",
    )

    with pytest.raises(FileNotFoundError):
        TrustedKeyRegistry.from_file(
            credentials.registry_path,
        )


def test_invalid_registry_json(credentials):
    """Отклоняет повреждённый JSON."""
    credentials.registry_path.write_text(
        "invalid-json",
        encoding="utf-8",
    )

    with pytest.raises(json.JSONDecodeError):
        TrustedKeyRegistry.from_file(
            credentials.registry_path,
        )


@pytest.mark.parametrize(
    "content",
    [
        "{}",
        "null",
        '"invalid"',
        "[null]",
        "[123]",
    ],
)
def test_invalid_registry_structure(
    credentials,
    content,
):
    """Отклоняет некорректную структуру реестра."""
    credentials.registry_path.write_text(
        content,
        encoding="utf-8",
    )

    with pytest.raises((ValueError, TypeError)):
        TrustedKeyRegistry.from_file(
            credentials.registry_path,
        )


def test_reject_non_ed25519_public_key(credentials):
    """Отклоняет ключ неподдерживаемого алгоритма."""
    rsa_key = generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )

    public_key_path = credentials.registry_path.parent / "backend-public.pem"

    public_key_path.write_bytes(
        rsa_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )

    with pytest.raises(
        (TypeError, ValueError),
        match="Ed25519 public key is required",
    ):
        TrustedKeyRegistry.from_file(
            credentials.registry_path,
        )


def test_registry_authenticates_backend(credentials):
    """Проверяет JWT с ключом из файловой конфигурации."""
    registry = TrustedKeyRegistry.from_file(
        credentials.registry_path,
    )

    validator = ServiceTokenValidator(registry)

    authenticated = validator.authenticate(
        credentials.backend_token(),
    )

    assert authenticated.context.service.is_backend


def test_registry_authenticates_worker(credentials):
    """Проверяет Worker JWT с ключом из реестра."""
    registry = TrustedKeyRegistry.from_file(
        credentials.registry_path,
    )

    validator = ServiceTokenValidator(registry)

    authenticated = validator.authenticate(
        credentials.worker_token(),
    )

    assert authenticated.context.worker_id == "worker-01"


def test_backend_key_rotation(credentials):
    """Поддерживает одновременное доверие старому и новому ключу."""
    new_key = Ed25519PrivateKey.generate()

    new_key_path = credentials.registry_path.parent / "backend-v2-public.pem"

    new_key_path.write_bytes(
        new_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )

    records = json.loads(
        credentials.registry_path.read_text(
            encoding="utf-8",
        )
    )

    records.append(
        {
            "kid": "backend-v2",
            "service_kind": "backend_service",
            "subject": "backend-service",
            "public_key_path": new_key_path.name,
        }
    )

    credentials.registry_path.write_text(
        json.dumps(records),
        encoding="utf-8",
    )

    registry = TrustedKeyRegistry.from_file(
        credentials.registry_path,
    )

    validator = ServiceTokenValidator(registry)

    old_token = credentials.backend_token()

    # Используется только для получения тестовых claims.
    # Проверка подписи выполняется ниже через Validator.
    payload = jwt.decode(
        old_token,
        options={"verify_signature": False},
    )

    new_token = jwt.encode(
        payload,
        new_key,
        algorithm="EdDSA",
        headers={
            "kid": "backend-v2",
            "typ": "JWT",
        },
    )

    old_context = validator.authenticate(old_token).context

    new_context = validator.authenticate(new_token).context

    assert old_context == new_context


def test_public_key_cannot_have_multiple_owners(
    credentials,
):
    """Запрещает общий публичный ключ разных сервисов."""
    records = json.loads(
        credentials.registry_path.read_text(
            encoding="utf-8",
        )
    )

    records[1]["public_key_path"] = records[0]["public_key_path"]

    credentials.registry_path.write_text(
        json.dumps(records),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="Public key cannot belong to multiple service identities",
    ):
        TrustedKeyRegistry.from_file(
            credentials.registry_path,
        )
