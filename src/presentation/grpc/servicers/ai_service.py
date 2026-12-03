from ai.v1 import (
    ai_service_pb2,
    ai_service_pb2_grpc,
)

import grpc


class AIService(ai_service_pb2_grpc.AIServiceServicer):
    """Предоставляет gRPC API аналитических исследований."""

    async def StartResearch(
        self,
        request: ai_service_pb2.StartResearchRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.StartResearchResponse:
        """Принимает запрос на создание исследования."""
        await context.abort(
            grpc.StatusCode.UNIMPLEMENTED,
            "StartResearch is not implemented yet",
        )
