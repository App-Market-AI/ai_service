from src.application.ports.capacity_repository import (
    CapacityRepositoryPort,
)
from src.application.schemas.research_request import (
    StartResearchDTO,
)
from src.domain.research.capacity import (
    CapacityLimitError,
    CapacityLimits,
)
from src.domain.research.errors import (
    PermissionDeniedError,
    ResourceExhaustedError,
)
from src.domain.research.limits import EffectiveLimits
from src.domain.tenant.admission_policy import (
    AdmissionPolicy,
    TenantAdmissionDisabledError,
)


class AdmissionControlService:
    """Координирует проверки допуска новых исследований."""

    def __init__(
        self,
        policy: AdmissionPolicy,
        *,
        retry_after_seconds: int = 3,
    ) -> None:
        if type(retry_after_seconds) is not int or not 1 <= retry_after_seconds <= 3600:
            raise ValueError("Invalid retry delay")

        self._policy = policy

        self._retry_after_seconds = retry_after_seconds

    async def admit(
        self,
        *,
        request: StartResearchDTO,
        capacity_repository: CapacityRepositoryPort,
        tenant_limits: CapacityLimits,
        tenant_weight: int = 1,
    ) -> EffectiveLimits:
        """Проверяет запрос и резервирует pending capacity."""
        # Проверяем ресурсные ограничения нового исследования.
        effective_limits = self._policy.resolve_limits(
            query=request.query,
            requested_limits=request.limits,
        )

        try:
            # Repository проверяет eligibility и capacity
            # под блокировками global и tenant rows.
            await capacity_repository.reserve(
                tenant_id=request.identity.tenant_id,
                limits=tenant_limits,
                weight=tenant_weight,
            )

        except TenantAdmissionDisabledError as exc:
            raise PermissionDeniedError() from exc

        except CapacityLimitError as exc:
            raise ResourceExhaustedError(
                retry_after_seconds=self._retry_after_seconds,
            ) from exc

        return effective_limits
