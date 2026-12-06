import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    load_pem_public_key,
)

from src.domain.security.enums import ServiceKind
from src.domain.security.identity import ServiceIdentity


@dataclass(frozen=True, slots=True)
class TrustedServiceKey:
    """Содержит доверенный публичный ключ микросервиса."""

    kid: str

    identity: ServiceIdentity

    public_key: Ed25519PublicKey

    def __post_init__(self) -> None:
        """Проверяет конфигурацию доверенного ключа."""
        if (
            not isinstance(self.kid, str)
            or not self.kid
            or len(self.kid) > 128
            or not self.kid.isascii()
            or any(
                not (character.isalnum() or character in "-_.")
                for character in self.kid
            )
        ):
            raise ValueError("Invalid trusted key identifier")

        if not isinstance(
            self.identity,
            ServiceIdentity,
        ):
            raise ValueError("Invalid trusted service identity")  # noqa: TRY004

        if not isinstance(  # pyright: ignore[reportUnnecessaryIsInstance]
            self.public_key,
            Ed25519PublicKey,
        ):
            raise ValueError("Ed25519 public key is required")  # noqa: TRY004


class TrustedKeyRegistry:
    """Хранит реестр доверенных ключей микросервисов."""

    def __init__(
        self,
        keys: Iterable[TrustedServiceKey],
    ) -> None:
        """Создаёт реестр и проверяет уникальность ключей."""
        self._keys: dict[str, TrustedServiceKey] = {}

        key_owners: dict[bytes, ServiceIdentity] = {}

        for key in keys:
            if key.kid in self._keys:
                raise ValueError("Duplicate trusted key identifier")

            raw_key = key.public_key.public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw,
            )

            existing_owner = key_owners.get(raw_key)

            if existing_owner is not None and existing_owner != key.identity:
                raise ValueError(
                    "Public key cannot belong to multiple service identities"
                )

            key_owners[raw_key] = key.identity

            self._keys[key.kid] = key

        if not self._keys:
            raise ValueError("Trusted key registry is empty")

    def get(
        self,
        kid: str,
    ) -> TrustedServiceKey | None:
        """Возвращает доверенный ключ по идентификатору."""
        return self._keys.get(kid)

    @classmethod
    def from_file(
        cls,
        path: Path,
    ) -> TrustedKeyRegistry:
        """Загружает доверенные ключи из конфигурации."""
        records = json.loads(path.read_text(encoding="utf-8"))

        if not isinstance(records, list):
            raise ValueError("Invalid trusted key configuration")  # noqa: TRY004

        keys: list[TrustedServiceKey] = []

        for record in records:
            if not isinstance(record, dict):
                raise ValueError("Invalid trusted key record")  # noqa: TRY004

            key_path = Path(record["public_key_path"])

            if not key_path.is_absolute():
                key_path = path.parent / key_path

            public_key = load_pem_public_key(key_path.read_bytes())

            if not isinstance(
                public_key,
                Ed25519PublicKey,
            ):
                raise ValueError("Ed25519 public key is required")  # noqa: TRY004

            keys.append(
                TrustedServiceKey(
                    kid=record["kid"],
                    identity=ServiceIdentity(
                        service_kind=ServiceKind(record["service_kind"]),
                        subject=record["subject"],
                    ),
                    public_key=public_key,
                )
            )

        return cls(keys)
