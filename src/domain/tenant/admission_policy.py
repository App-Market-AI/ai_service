from dataclasses import dataclass

from src.domain.research.limits import (
    EffectiveLimits,
    LimitsPolicy,
    ResearchLimits,
)
from src.domain.research.validation import normalize_query


class TenantAdmissionDisabledError(RuntimeError):
    """Приём новых исследований для tenant отключён."""


@dataclass(frozen=True, slots=True)
class AdmissionPolicy:
    """Определяет правила допуска новых исследований."""

    limits_policy: LimitsPolicy

    max_query_length: int = 10_000

    def __post_init__(self) -> None:
        """Проверяет конфигурацию политики допуска."""
        if not isinstance(
            self.limits_policy,
            LimitsPolicy,
        ):
            raise ValueError("Invalid limits policy")  # noqa: TRY004

        if (
            type(self.max_query_length) is not int
            or not 1 <= self.max_query_length <= 10_000
        ):
            raise ValueError("Invalid maximum query length")

    @staticmethod
    def ensure_tenant_eligible(
        admission_enabled: bool,
    ) -> None:
        """Проверяет возможность приёма новых исследований."""
        if type(admission_enabled) is not bool:
            raise ValueError("Invalid tenant admission state")  # pyright: ignore[reportUnreachable]

        if not admission_enabled:
            raise TenantAdmissionDisabledError("Tenant admission is disabled")

    def resolve_limits(
        self,
        *,
        query: str,
        requested_limits: ResearchLimits,
    ) -> EffectiveLimits:
        """Проверяет запрос и вычисляет разрешённые ресурсы."""
        normalize_query(
            query,
            max_length=self.max_query_length,
        )

        if not isinstance(
            requested_limits,
            ResearchLimits,
        ):
            raise ValueError("Invalid research limits")  # noqa: TRY004

        return self.limits_policy.resolve(
            requested_limits,
        )
