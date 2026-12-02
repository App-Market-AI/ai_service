from ai.v1 import (
    ai_service_pb2,
    ai_service_pb2_grpc,
)

import grpc


class AIService(ai_service_pb2_grpc.AIServiceServicer):
    """
    AI gRPC API Service
    """

    def __init__(
        self,
    ):
        pass

    async def StartResearch(
        self,
        request: ai_service_pb2.StartResearchRequest,
        context: grpc.aio.ServicerContext,
    ):
        """
        Запрос на исследование
        """
        pass
