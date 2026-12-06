from src.application.ports.unit_of_work import (
    SecureUnitOfWorkFactoryPort,
    UnitOfWorkPort,
)
from src.application.schemas.research_request import (
    StartResearchDTO,
)
from src.application.schemas.research_response import (
    StartResearchResponseDTO,
)
from src.application.use_cases.start_research import (
    StartResearchConfig,
    StartResearchService,
)
from src.domain.research.limits import LimitsPolicy
from src.domain.security.context import SecurityContext
from src.domain.security.enums import SecurityPermission
from src.domain.security.policy import SecurityPolicy


class SecureStartResearchService:
    """Выполняет StartResearch с подтверждённой identity."""

    def __init__(
        self,
        unit_of_work_factory: SecureUnitOfWorkFactoryPort,
        limits_policy: LimitsPolicy,
        config: StartResearchConfig,
    ) -> None:
        self._unit_of_work_factory = unit_of_work_factory
        self._limits_policy = limits_policy
        self._config = config

    async def execute(
        self,
        request: StartResearchDTO,
        *,
        security_context: SecurityContext | None,
    ) -> StartResearchResponseDTO:
        """Проверяет разрешения и выполняет защищённое исследование."""
        context = SecurityPolicy.require_context(
            security_context,
        )

        SecurityPolicy.ensure_permission(
            context,
            SecurityPermission.START_RESEARCH,
        )

        SecurityPolicy.ensure_research_identity(
            context,
            request.identity,
        )

        def create_uow() -> UnitOfWorkPort:
            """Создаёт транзакцию с неизменяемым контекстом RPC."""
            return self._unit_of_work_factory(
                security_context=context,
            )

        service = StartResearchService(
            unit_of_work_factory=create_uow,
            limits_policy=self._limits_policy,
            config=self._config,
        )

        return await service.execute(request)
