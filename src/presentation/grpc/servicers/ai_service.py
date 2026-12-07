from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Never

from ai.v1 import (
    ai_service_pb2,
    ai_service_pb2_grpc,
)

import grpc
from src.application.ports import (
    CancelRunUseCase,
    GetRunUseCase,
    StartResearchUseCase,
    WatchRunUseCase,
)
from src.application.use_cases.secure_cancel_run import (
    SecureCancelRunService,
)
from src.application.use_cases.secure_start_research import (
    SecureStartResearchService,
)
from src.core import settings
from src.core.research_policy import create_limits_policy
from src.domain.research.limits import LimitsPolicy
from src.presentation.grpc.interceptors.context import (
    get_request_context,
)
from src.presentation.grpc.mappers import (
    ResearchRequestMapper,
    ResearchResponseMapper,
)


class AIService(ai_service_pb2_grpc.AIServiceServicer):
    """Транспортный адаптер Application Use Cases."""

    def __init__(
        self,
        *,
        request_mapper: ResearchRequestMapper | None = None,
        response_mapper: ResearchResponseMapper | None = None,
        limits_policy: LimitsPolicy | None = None,
        start_research: StartResearchUseCase | None = None,
        get_run: GetRunUseCase | None = None,
        cancel_run: CancelRunUseCase | None = None,
        watch_run: WatchRunUseCase | None = None,
        secure_start_research: SecureStartResearchService | None = None,
        secure_cancel_run: SecureCancelRunService | None = None,
    ) -> None:
        self._request_mapper = (
            request_mapper if request_mapper is not None else ResearchRequestMapper()
        )

        self._response_mapper = (
            response_mapper if response_mapper is not None else ResearchResponseMapper()
        )

        # Временная политика для RPC без реализации Use Case.
        self._limits_policy = (
            limits_policy
            if limits_policy is not None
            else create_limits_policy(settings)
        )

        self._start_research = start_research
        self._get_run = get_run
        self._cancel_run = cancel_run
        self._watch_run = watch_run
        self._secure_start_research = secure_start_research

        self._secure_cancel_run = secure_cancel_run

        if cancel_run is not None and secure_cancel_run is not None:
            raise ValueError(
                "Conflicting CancelRun implementations",
            )

        if start_research is not None and secure_start_research is not None:
            raise ValueError("Conflicting StartResearch implementations")

    @staticmethod
    async def _abort_unimplemented(
        context: grpc.aio.ServicerContext,
        method_name: str,
    ) -> Never:
        """Отклоняет RPC без подключённого Use Case."""
        await context.abort(
            grpc.StatusCode.UNIMPLEMENTED,
            f"{method_name} is not implemented yet",
        )

        raise RuntimeError("gRPC context.abort returned unexpectedly")

    async def StartResearch(
        self,
        request: ai_service_pb2.StartResearchRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.StartResearchResponse:
        """Принимает аутентифицированный запрос исследования."""
        request_context = get_request_context()

        dto = self._request_mapper.map_start_research(
            request=request,
            context=request_context,
        )

        secure_use_case = self._secure_start_research

        if secure_use_case is not None:
            result = await secure_use_case.execute(
                dto,
                security_context=request_context.security_context,
            )

            return self._response_mapper.map_start_research(
                result,
            )

        use_case = self._start_research

        if use_case is None:
            self._limits_policy.resolve(dto.limits)

            await self._abort_unimplemented(
                context,
                "StartResearch",
            )

        result = await use_case.execute(dto)

        return self._response_mapper.map_start_research(
            result,
        )

    async def GetRun(
        self,
        request: ai_service_pb2.GetRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.GetRunResponse:
        """Возвращает текущее состояние исследования."""
        dto = self._request_mapper.map_get_run(
            request=request,
            context=get_request_context(),
        )

        use_case = self._get_run

        if use_case is None:
            await self._abort_unimplemented(
                context,
                "GetRun",
            )

        result = await use_case.execute(dto)

        return self._response_mapper.map_get_run(
            result,
        )

    async def CancelRun(
        self,
        request: ai_service_pb2.CancelRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.CancelRunResponse:
        """Запрашивает защищённую отмену исследования."""
        request_context = get_request_context()

        dto = self._request_mapper.map_cancel_run(
            request=request,
            context=request_context,
        )

        secure_use_case = self._secure_cancel_run

        if secure_use_case is not None:
            result = await secure_use_case.execute(
                dto,
                security_context=request_context.security_context,
            )

            return self._response_mapper.map_cancel_run(
                result,
            )

        use_case = self._cancel_run

        if use_case is None:
            await self._abort_unimplemented(
                context,
                "CancelRun",
            )

        result = await use_case.execute(dto)

        return self._response_mapper.map_cancel_run(
            result,
        )

    async def WatchRun(
        self,
        request: ai_service_pb2.WatchRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> AsyncIterator[ai_service_pb2.RunEvent]:
        """Передаёт клиенту поток событий исследования."""
        dto = self._request_mapper.map_watch_run(
            request=request,
            context=get_request_context(),
        )

        use_case = self._watch_run

        if use_case is None:
            await self._abort_unimplemented(
                context,
                "WatchRun",
            )

        events = use_case.execute(dto)

        async with aclosing(events):
            async for event in events:
                yield self._response_mapper.map_run_event(
                    event,
                )
