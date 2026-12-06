from dataclasses import dataclass

from src.domain.security.enums import ServiceKind


@dataclass(frozen=True, slots=True)
class ServiceIdentity:
    """Идентифицирует аутентифицированный микросервис."""

    service_kind: ServiceKind

    subject: str

    def __post_init__(self) -> None:
        """Проверяет корректность идентификатора сервиса."""
        if not isinstance(
            self.service_kind,
            ServiceKind,
        ):
            raise ValueError("Invalid service kind")  # noqa: TRY004

        if not isinstance(self.subject, str):
            raise ValueError("Invalid service subject")  # noqa: TRY004

        if (
            not self.subject
            or len(self.subject) > 128
            or self.subject != self.subject.strip()
            or not self.subject.isascii()
            or any(not character.isprintable() for character in self.subject)
        ):
            raise ValueError("Invalid service subject")

    @property
    def is_backend(self) -> bool:
        """Проверяет принадлежность к Backend Service."""
        return self.service_kind == ServiceKind.BACKEND

    @property
    def is_worker(self) -> bool:
        """Проверяет принадлежность к AI Worker Service."""
        return self.service_kind == ServiceKind.AI_WORKER
