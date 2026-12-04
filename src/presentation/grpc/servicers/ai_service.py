from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Never

from ai.v1 import (
    ai_service_pb2,
    ai_service_pb2_grpc,
)

import grpc
from src.core import settings
from src.core.research_policy import create_limits_policy
from src.domain.research.limits import LimitsPolicy
from src.domain.research.validation import (
    ResearchValidationError,
)
from src.presentation.grpc.interceptors.context import (
    get_request_context,
)
from src.presentation.grpc.mappers import ResearchRequestMapper


class AIService(ai_service_pb2_grpc.AIServiceServicer):
    """Предоставляет gRPC API аналитических исследований."""

    def __init__(
        self,
        *,
        request_mapper: ResearchRequestMapper | None = None,
        limits_policy: LimitsPolicy | None = None,
    ) -> None:
        self._request_mapper = (
            request_mapper if request_mapper is not None else ResearchRequestMapper()
        )

        self._limits_policy = (
            limits_policy
            if limits_policy is not None
            else create_limits_policy(settings)
        )

    @staticmethod
    async def _abort_unimplemented(
        context: grpc.aio.ServicerContext,
        method_name: str,
    ) -> Never:
        """Завершает вызов нереализованного RPC."""
        await context.abort(
            grpc.StatusCode.UNIMPLEMENTED,
            f"{method_name} is not implemented yet",
        )

        raise RuntimeError("gRPC context.abort returned unexpectedly")

    @staticmethod
    async def _abort_invalid_argument(
        context: grpc.aio.ServicerContext,
        error: ResearchValidationError,
    ) -> Never:
        """Возвращает безопасную ошибку валидации."""
        await context.abort(
            grpc.StatusCode.INVALID_ARGUMENT,
            str(error),
        )

        raise RuntimeError("gRPC context.abort returned unexpectedly")

    async def StartResearch(
        self,
        request: ai_service_pb2.StartResearchRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.StartResearchResponse:
        """Валидирует запрос создания исследования."""
        try:
            dto = self._request_mapper.map_start_research(
                request=request,
                context=get_request_context(),
            )

            # Временно проверяем политику нового Run.
            # На D-06 resolve будет выполняться после
            # проверки существующего idempotency key.
            self._limits_policy.resolve(dto.limits)

        except ResearchValidationError as exc:
            await self._abort_invalid_argument(
                context,
                exc,
            )

        await self._abort_unimplemented(
            context,
            "StartResearch",
        )

    async def GetRun(
        self,
        request: ai_service_pb2.GetRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.GetRunResponse:
        """Валидирует запрос получения исследования."""
        try:
            self._request_mapper.map_get_run(
                request=request,
                context=get_request_context(),
            )

        except ResearchValidationError as exc:
            await self._abort_invalid_argument(
                context,
                exc,
            )

        await self._abort_unimplemented(
            context,
            "GetRun",
        )

    async def CancelRun(
        self,
        request: ai_service_pb2.CancelRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.CancelRunResponse:
        """Валидирует запрос отмены исследования."""
        try:
            self._request_mapper.map_cancel_run(
                request=request,
                context=get_request_context(),
            )

        except ResearchValidationError as exc:
            await self._abort_invalid_argument(
                context,
                exc,
            )

        await self._abort_unimplemented(
            context,
            "CancelRun",
        )

    async def WatchRun(
        self,
        request: ai_service_pb2.WatchRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> AsyncIterator[ai_service_pb2.RunEvent]:
        """Валидирует запрос получения событий."""
        try:
            self._request_mapper.map_watch_run(
                request=request,
                context=get_request_context(),
            )

        except ResearchValidationError as exc:
            await self._abort_invalid_argument(
                context,
                exc,
            )

        await self._abort_unimplemented(
            context,
            "WatchRun",
        )

        # Временное сохранение интерфейса async generator.
        yield ai_service_pb2.RunEvent()
