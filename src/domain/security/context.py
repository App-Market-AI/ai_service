from dataclasses import dataclass

from src.domain.research.identity import ResearchIdentity
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import (
    InvalidSecurityContextError,
)
from src.domain.security.identity import ServiceIdentity


@dataclass(frozen=True, slots=True)
class SecurityContext:
    """Содержит подтверждённую идентичность вызывающей стороны."""

    service: ServiceIdentity

    research_identity: ResearchIdentity | None = None

    worker_id: str | None = None

    def __post_init__(self) -> None:
        """Проверяет допустимую комбинацию идентификаторов."""
        if not isinstance(
            self.service,
            ServiceIdentity,
        ):
            raise InvalidSecurityContextError("Service identity is required")

        if self.service.service_kind == ServiceKind.BACKEND:
            self._validate_backend_context()

        elif self.service.service_kind == ServiceKind.AI_WORKER:
            self._validate_worker_context()

        else:
            raise InvalidSecurityContextError("Unsupported service identity")

    def _validate_backend_context(self) -> None:
        """Проверяет пользовательский контекст Backend."""
        if not isinstance(
            self.research_identity,
            ResearchIdentity,
        ):
            raise InvalidSecurityContextError("Research identity is required")

        if self.worker_id is not None:
            raise InvalidSecurityContextError("Backend cannot provide worker identity")

    def _validate_worker_context(self) -> None:
        """Проверяет контекст исполнительного Worker."""
        if self.research_identity is not None:
            raise InvalidSecurityContextError("Worker cannot impersonate a user")

        if not isinstance(self.worker_id, str):
            raise InvalidSecurityContextError("Worker identity is required")

        if (
            not self.worker_id
            or len(self.worker_id) > 128
            or self.worker_id != self.worker_id.strip()
            or "\x00" in self.worker_id
        ):
            raise InvalidSecurityContextError("Invalid worker identity")

    @classmethod
    def for_backend(
        cls,
        *,
        service: ServiceIdentity,
        identity: ResearchIdentity,
    ) -> SecurityContext:
        """Создаёт пользовательский контекст Backend."""
        if not service.is_backend:
            raise InvalidSecurityContextError("Backend service identity is required")

        return cls(
            service=service,
            research_identity=identity,
        )

    @classmethod
    def for_worker(
        cls,
        *,
        service: ServiceIdentity,
        worker_id: str,
    ) -> SecurityContext:
        """Создаёт контекст исполнительного Worker."""
        if not service.is_worker:
            raise InvalidSecurityContextError("Worker service identity is required")

        return cls(
            service=service,
            worker_id=worker_id,
        )
