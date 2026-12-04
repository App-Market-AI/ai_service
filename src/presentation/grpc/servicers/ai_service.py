from collections.abc import AsyncIterator
from typing import Never

from ai.v1 import (
    ai_service_pb2,
    ai_service_pb2_grpc,
)

import grpc


class AIService(ai_service_pb2_grpc.AIServiceServicer):
    """Предоставляет gRPC API аналитических исследований."""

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

    async def StartResearch(
        self,
        request: ai_service_pb2.StartResearchRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.StartResearchResponse:
        """Принимает запрос на создание исследования."""
        await self._abort_unimplemented(
            context=context,
            method_name="StartResearch",
        )

    async def GetRun(
        self,
        request: ai_service_pb2.GetRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.GetRunResponse:
        """Возвращает состояние и результат исследования."""
        await self._abort_unimplemented(
            context=context,
            method_name="GetRun",
        )

    async def CancelRun(
        self,
        request: ai_service_pb2.CancelRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.CancelRunResponse:
        """Запрашивает отмену исследования."""
        await self._abort_unimplemented(
            context=context,
            method_name="CancelRun",
        )

    async def WatchRun(
        self,
        request: ai_service_pb2.WatchRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> AsyncIterator[ai_service_pb2.RunEvent]:
        """Возвращает поток событий исследования."""
        await self._abort_unimplemented(
            context=context,
            method_name="WatchRun",
        )

        # Сохраняем интерфейс асинхронного генератора.
        yield ai_service_pb2.RunEvent()
