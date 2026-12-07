import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address
from pathlib import Path
from uuid import uuid4

import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)
from cryptography.hazmat.primitives.asymmetric.rsa import (
    generate_private_key,
)
from cryptography.x509.oid import (
    ExtendedKeyUsageOID,
    NameOID,
)


@dataclass(frozen=True, slots=True)
class TestServiceCredentials:
    """Содержит временные credentials для security-тестов."""

    backend_private_key: Ed25519PrivateKey

    worker_private_key: Ed25519PrivateKey

    second_worker_private_key: Ed25519PrivateKey

    registry_path: Path

    certificate_path: Path

    private_key_path: Path

    ca_certificate: bytes

    def get_worker_private_key(
        self,
        worker_id: str,
    ) -> Ed25519PrivateKey:
        """Возвращает приватный ключ указанного тестового Worker."""
        match worker_id:
            case "worker-01":
                return self.worker_private_key

            case "worker-02":
                return self.second_worker_private_key

            case _:
                raise ValueError(
                    f"Unknown test worker: {worker_id}",
                )

    @staticmethod
    def get_worker_key_id(
        worker_id: str,
    ) -> str:
        """Возвращает идентификатор ключа тестового Worker."""
        match worker_id:
            case "worker-01":
                return "worker-v1"

            case "worker-02":
                return "worker-02-v1"

            case _:
                raise ValueError(
                    f"Unknown test worker: {worker_id}",
                )

    def backend_token(
        self,
        *,
        tenant_id: str = "125",
        user_id: str = "408",
        issued_at_offset: int = 0,
    ) -> str:
        """Выпускает тестовый Service Token Backend."""
        now = int(datetime.now(UTC).timestamp()) + issued_at_offset

        return jwt.encode(
            {
                "iss": "backend_service",
                "sub": "backend-service",
                "aud": "ai_service",
                "iat": now,
                "nbf": now,
                "exp": now + 60,
                "jti": str(uuid4()),
                "tenant_id": tenant_id,
                "user_id": user_id,
            },
            self.backend_private_key,
            algorithm="EdDSA",
            headers={
                "kid": "backend-v1",
                "typ": "JWT",
            },
        )

    def worker_token(
        self,
        *,
        worker_id: str = "worker-01",
    ) -> str:
        """Выпускает тестовый Service Token указанного Worker."""
        now = int(datetime.now(UTC).timestamp())

        return jwt.encode(
            {
                "iss": "ai_worker_service",
                "sub": worker_id,
                "aud": "ai_service",
                "iat": now,
                "nbf": now,
                "exp": now + 60,
                "jti": str(uuid4()),
                "worker_id": worker_id,
            },
            self.get_worker_private_key(worker_id),
            algorithm="EdDSA",
            headers={
                "kid": self.get_worker_key_id(worker_id),
                "typ": "JWT",
            },
        )

    def server_settings(self) -> dict[str, object]:
        """Возвращает настройки защищённого gRPC Server."""
        return {
            "SERVICE_AUTH_ENABLED": True,
            "SERVICE_AUTH_AUDIENCE": "ai_service",
            "SERVICE_AUTH_MAX_TOKEN_LIFETIME_SECONDS": 60,
            "SERVICE_AUTH_CLOCK_SKEW_SECONDS": 5,
            "SERVICE_AUTH_MAX_TOKEN_LENGTH": 4096,
            "SERVICE_AUTH_TRUSTED_KEYS_PATH": self.registry_path,
            "GRPC_TLS_ENABLED": True,
            "GRPC_TLS_CERTIFICATE_PATH": self.certificate_path,
            "GRPC_TLS_PRIVATE_KEY_PATH": self.private_key_path,
            "GRPC_REFLECTION_ENABLED": False,
            "GRPC_SHUTDOWN_GRACE": 0,
        }


def create_tls_credentials(
    directory: Path,
) -> tuple[Path, Path, bytes]:
    """Создаёт тестовый CA и TLS-сертификат AI Service."""
    now = datetime.now(UTC)

    ca_key = generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )

    ca_name = x509.Name(
        [
            x509.NameAttribute(
                NameOID.COMMON_NAME,
                "AppMarketAI Test CA",
            ),
        ]
    )

    ca_certificate = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.BasicConstraints(
                ca=True,
                path_length=0,
            ),
            critical=True,
        )
        .sign(
            ca_key,
            hashes.SHA256(),
        )
    )

    server_key = generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )

    server_name = x509.Name(
        [
            x509.NameAttribute(
                NameOID.COMMON_NAME,
                "localhost",
            ),
        ]
    )

    server_certificate = (
        x509.CertificateBuilder()
        .subject_name(server_name)
        .issuer_name(ca_name)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.BasicConstraints(
                ca=False,
                path_length=None,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.IPAddress(IPv4Address("127.0.0.1")),
                ]
            ),
            critical=False,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(
            ca_key,
            hashes.SHA256(),
        )
    )

    certificate_path = directory / "server-cert.pem"

    private_key_path = directory / "server-key.pem"

    certificate_path.write_bytes(
        server_certificate.public_bytes(serialization.Encoding.PEM)
    )

    private_key_path.write_bytes(
        server_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )

    private_key_path.chmod(0o600)

    ca_certificate_bytes = ca_certificate.public_bytes(serialization.Encoding.PEM)

    return (
        certificate_path,
        private_key_path,
        ca_certificate_bytes,
    )


def create_service_credentials(
    directory: Path,
) -> TestServiceCredentials:
    """Создаёт независимые credentials Backend и двух Worker."""
    directory.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

    backend_key = Ed25519PrivateKey.generate()

    worker_key = Ed25519PrivateKey.generate()

    second_worker_key = Ed25519PrivateKey.generate()

    backend_public_key_path = directory / "backend-public.pem"

    worker_public_key_path = directory / "worker-public.pem"

    second_worker_public_key_path = directory / "worker-02-public.pem"

    for key, path in (
        (
            backend_key,
            backend_public_key_path,
        ),
        (
            worker_key,
            worker_public_key_path,
        ),
        (
            second_worker_key,
            second_worker_public_key_path,
        ),
    ):
        path.write_bytes(
            key.public_key().public_bytes(
                encoding=serialization.Encoding.PEM,
                format=(serialization.PublicFormat.SubjectPublicKeyInfo),
            ),
        )

    registry_path = directory / "trusted-service-keys.json"

    registry_path.write_text(
        json.dumps(
            [
                {
                    "kid": "backend-v1",
                    "service_kind": "backend_service",
                    "subject": "backend-service",
                    "public_key_path": (backend_public_key_path.name),
                },
                {
                    "kid": "worker-v1",
                    "service_kind": "ai_worker_service",
                    "subject": "worker-01",
                    "public_key_path": (worker_public_key_path.name),
                },
                {
                    "kid": "worker-02-v1",
                    "service_kind": "ai_worker_service",
                    "subject": "worker-02",
                    "public_key_path": (second_worker_public_key_path.name),
                },
            ],
            indent=2,
        ),
        encoding="utf-8",
    )

    (
        certificate_path,
        private_key_path,
        ca_certificate,
    ) = create_tls_credentials(directory)

    return TestServiceCredentials(
        backend_private_key=backend_key,
        worker_private_key=worker_key,
        second_worker_private_key=second_worker_key,
        registry_path=registry_path,
        certificate_path=certificate_path,
        private_key_path=private_key_path,
        ca_certificate=ca_certificate,
    )
