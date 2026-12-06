from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from src.application.schemas.research_request import (
    StartResearchDTO,
)
from src.domain.research.capacity import CapacityLimits
from src.domain.research.events import (
    ResearchEvent,
    ResearchEventType,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import (
    EffectiveLimits,
    ResearchLimits,
)
from src.domain.research.models import ResearchRequest
from src.domain.research.policies import ResearchLifecyclePolicy

TENANT_LIMITS = CapacityLimits(
    max_active=5,
    max_pending_admission=20,
    max_outstanding=25,
)


def build_research(
    *,
    tenant_id: int = 125,
    user_id: int = 408,
):
    """Создаёт полноценную доменную модель исследования."""
    identity = ResearchIdentity(
        tenant_id=tenant_id,
        user_id=user_id,
    )

    requested_limits = ResearchLimits(
        max_cost_usd=Decimal("0.05"),
        max_tool_calls=20,
        deadline_seconds=120,
        max_total_tokens=50_000,
    )

    dto = StartResearchDTO(
        request_id=uuid4(),
        identity=identity,
        query="Analyze Spotify user reviews",
        limits=requested_limits,
    )

    request = ResearchRequest(
        request_id=dto.request_id,
        identity=identity,
        query=dto.query,
        requested_limits=requested_limits,
        effective_limits=EffectiveLimits(
            max_cost_usd=Decimal("0.05"),
            max_tool_calls=20,
            deadline_seconds=120,
            max_total_tokens=50_000,
            max_llm_calls=10,
        ),
        payload_hash=dto.payload_hash(),
    )

    return ResearchLifecyclePolicy.create(
        run_id=uuid4(),
        request=request,
        now=datetime.now(UTC),
        graph_version="1",
        state_schema_version=1,
        model_policy_version="1",
    )


def build_accepted_event(run):
    """Создаёт начальное durable событие."""
    return ResearchEvent(
        run_id=run.run_id,
        seq=run.event_seq,
        event_type=ResearchEventType.RUN_ACCEPTED,
        payload_json='{"status":"accepted"}',
        created_at=run.created_at,
    )


async def persist_research(
    uow_factory,
    run,
):
    """Атомарно сохраняет Run, capacity и первое событие."""
    async with uow_factory() as uow:
        await uow.capacity.reserve(
            tenant_id=run.tenant_id,
            limits=TENANT_LIMITS,
        )

        await uow.research.create(run)

        await uow.events.append(
            build_accepted_event(run),
        )

        await uow.commit()
