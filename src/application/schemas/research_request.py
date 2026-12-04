import hashlib
import json
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import ResearchLimits
from src.domain.research.validation import (
    MAX_INT64,
    ResearchValidationError,
    normalize_query,
    validate_integer,
    validate_uuid,
)

DEFAULT_QUERY_MAX_LENGTH: Final[int] = 10_000

PAYLOAD_SCHEMA_VERSION: Final[int] = 1


@dataclass(frozen=True, slots=True)
class StartResearchDTO:
    """Валидированный запрос создания исследования."""

    request_id: UUID

    identity: ResearchIdentity

    query: str

    limits: ResearchLimits

    def __post_init__(self) -> None:
        """Проверяет обязательные инварианты запроса."""
        validate_uuid(
            self.request_id,
            field_name="request_id",
        )

        if not isinstance(
            self.identity,
            ResearchIdentity,
        ):
            raise ResearchValidationError(
                "identity",
                "invalid research identity",
            )

        if not isinstance(
            self.limits,
            ResearchLimits,
        ):
            raise ResearchValidationError(
                "limits",
                "invalid research limits",
            )

        query = normalize_query(
            self.query,
            max_length=DEFAULT_QUERY_MAX_LENGTH,
        )

        object.__setattr__(
            self,
            "query",
            query,
        )

    def canonical_payload(self) -> bytes:
        """Создаёт детерминированное представление запроса."""
        payload = {
            "schema_version": PAYLOAD_SCHEMA_VERSION,
            "tenant_id": str(self.identity.tenant_id),
            "user_id": str(self.identity.user_id),
            "query": self.query,
            "limits": self.limits.canonical_dict(),
        }

        return json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")

    def payload_hash(self) -> bytes:
        """Вычисляет SHA-256 hash клиентского payload."""
        return hashlib.sha256(self.canonical_payload()).digest()

    def payload_hash_hex(self) -> str:
        """Возвращает SHA-256 hash в HEX-представлении."""
        return self.payload_hash().hex()


@dataclass(frozen=True, slots=True)
class GetRunDTO:
    """Валидированный запрос получения исследования."""

    run_id: UUID

    identity: ResearchIdentity

    def __post_init__(self) -> None:
        """Проверяет идентификатор и identity."""
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        if not isinstance(
            self.identity,
            ResearchIdentity,
        ):
            raise ResearchValidationError(
                "identity",
                "invalid research identity",
            )


@dataclass(frozen=True, slots=True)
class CancelRunDTO:
    """Валидированный запрос отмены исследования."""

    run_id: UUID

    identity: ResearchIdentity

    def __post_init__(self) -> None:
        """Проверяет идентификатор и identity."""
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        if not isinstance(
            self.identity,
            ResearchIdentity,
        ):
            raise ResearchValidationError(
                "identity",
                "invalid research identity",
            )


@dataclass(frozen=True, slots=True)
class WatchRunDTO:
    """Валидированный запрос получения событий."""

    run_id: UUID

    identity: ResearchIdentity

    after_seq: int = 0

    def __post_init__(self) -> None:
        """Проверяет идентификатор, identity и cursor."""
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        if not isinstance(
            self.identity,
            ResearchIdentity,
        ):
            raise ResearchValidationError(
                "identity",
                "invalid research identity",
            )

        validate_integer(
            self.after_seq,
            field_name="after_seq",
            minimum=0,
            maximum=MAX_INT64,
        )
