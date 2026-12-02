from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from src.infrastucture.postgres import PostgresClient
from src.infrastucture.redis import RedisClient
from src.presentation.grpc import AIService, GrpcServer


@asynccontextmanager
async def lifespan() -> AsyncIterator[GrpcServer]:
    """Запускает зависимости сервиса и освобождает их в обратном порядке."""
    async with AsyncExitStack() as resources:
        postgres = PostgresClient()
        resources.push_async_callback(postgres.disconnect)
        await postgres.connect()

        redis = RedisClient()
        resources.push_async_callback(redis.disconnect)
        await redis.connect()

        grpc_server = GrpcServer(AIService(), enable_logging_interceptor=False)
        resources.push_async_callback(grpc_server.stop)
        await grpc_server.start()

        yield grpc_server
