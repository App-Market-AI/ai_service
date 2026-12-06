from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import jwt

from src.domain.research.identity import (
    ResearchIdentity,
)
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import (
    InvalidSecurityContextError,
    UnauthenticatedError,
)
from src.security.trusted_keys import TrustedKeyRegistry


@dataclass(frozen=True, slots=True)
class AuthenticatedService:
    """Содержит подтверждённый контекст и срок credentials."""

    context: SecurityContext

    expires_at: datetime

    token_id: UUID


class ServiceTokenValidator:
    """Проверяет подпись и обязательные claims JWT."""

    def __init__(
        self,
        registry: TrustedKeyRegistry,
        *,
        audience: str = "ai_service",
        max_lifetime_seconds: int = 60,
        clock_skew_seconds: int = 5,
        max_token_length: int = 4096,
    ) -> None:
        self._registry = registry

        self._audience = audience

        self._max_lifetime_seconds = max_lifetime_seconds

        self._clock_skew_seconds = clock_skew_seconds

        self._max_token_length = max_token_length

        if (
            not audience
            or max_lifetime_seconds <= 0
            or clock_skew_seconds < 0
            or clock_skew_seconds >= max_lifetime_seconds
            or max_token_length <= 0
        ):
            raise ValueError("Invalid service token configuration")

    def authenticate(
        self,
        token: str,
    ) -> AuthenticatedService:
        """Аутентифицирует микросервис по подписанному токену."""
        try:
            return self._authenticate(token)

        except (
            jwt.InvalidTokenError,
            ValueError,
            TypeError,
            OverflowError,
            OSError,
            InvalidSecurityContextError,
        ):
            raise UnauthenticatedError("Invalid service credentials") from None

    def _authenticate(
        self,
        token: str,
    ) -> AuthenticatedService:
        """Проверяет JWT и создаёт доверенный контекст."""
        if (
            not isinstance(token, str)
            or not token
            or len(token) > self._max_token_length
            or not token.isascii()
            or token.count(".") != 2
        ):
            raise ValueError("Invalid service token")

        header = jwt.get_unverified_header(token)

        if header.get("alg") != "EdDSA":
            raise ValueError("Unsupported signing algorithm")

        if header.get("typ") != "JWT":
            raise ValueError("Invalid token type")

        # Не принимаем указания на внешние ключи
        # или неподдерживаемые расширения JWT.
        if any(
            field in header
            for field in (
                "jku",
                "jwk",
                "x5u",
                "x5c",
                "crit",
                "b64",
            )
        ):
            raise ValueError("Unsupported token header")

        kid = header.get("kid")

        if not isinstance(kid, str):
            raise ValueError("Missing key identifier")  # noqa: TRY004

        trusted_key = self._registry.get(kid)

        if trusted_key is None:
            raise ValueError("Unknown key identifier")

        identity = trusted_key.identity

        payload = jwt.decode(
            token,
            key=trusted_key.public_key,
            algorithms=["EdDSA"],
            audience=self._audience,
            issuer=identity.service_kind.value,
            leeway=self._clock_skew_seconds,
            options={
                "require": [
                    "iss",
                    "sub",
                    "aud",
                    "iat",
                    "nbf",
                    "exp",
                    "jti",
                ],
                "strict_aud": True,
            },
        )

        if payload.get("sub") != identity.subject:
            raise ValueError("Service subject mismatch")

        issued_at = payload["iat"]

        not_before = payload["nbf"]

        expires_at = payload["exp"]

        if any(
            type(value) is not int
            for value in (
                issued_at,
                not_before,
                expires_at,
            )
        ):
            raise ValueError("Invalid token timestamps")

        if not (0 < issued_at <= not_before < expires_at):
            raise ValueError("Invalid token lifetime")

        if expires_at - issued_at > self._max_lifetime_seconds:
            raise ValueError("Service token lifetime exceeded")

        now = datetime.now(UTC)

        expiration = datetime.fromtimestamp(
            expires_at,
            tz=UTC,
        )

        if expiration <= now:
            raise ValueError("Service token expired")

        token_id = UUID(payload["jti"])

        if token_id.int == 0 or str(token_id) != payload["jti"]:
            raise ValueError("Invalid service token identifier")

        if identity.service_kind == ServiceKind.BACKEND:
            if "worker_id" in payload:
                raise ValueError("Backend cannot provide worker identity")

            tenant_id = payload.get("tenant_id")
            user_id = payload.get("user_id")

            if not isinstance(tenant_id, str):
                raise TypeError("Invalid tenant identifier type")

            if not isinstance(user_id, str):
                raise TypeError("Invalid user identifier type")

            research_identity = ResearchIdentity.from_wire(
                tenant_id=tenant_id,
                user_id=user_id,
            )

            context = SecurityContext.for_backend(
                service=identity,
                identity=research_identity,
            )

        elif identity.service_kind == ServiceKind.AI_WORKER:
            if "tenant_id" in payload or "user_id" in payload:
                raise ValueError("Worker cannot impersonate a user")

            worker_id = payload.get("worker_id")

            if not isinstance(worker_id, str):
                raise TypeError("Invalid worker identifier type")

            if worker_id != identity.subject:
                raise ValueError("Worker subject mismatch")

            context = SecurityContext.for_worker(
                service=identity,
                worker_id=worker_id,
            )

        else:
            raise ValueError("Unsupported service identity")

        return AuthenticatedService(
            context=context,
            expires_at=expiration,
            token_id=token_id,
        )
