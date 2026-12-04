import argparse
import asyncio
import math

import grpc
from grpc_health.v1 import (
    health_pb2,
    health_pb2_grpc,
)

from src.core import settings


async def check_health(
    service: str,
    timeout: float,
) -> bool:
    """Проверяет состояние локального gRPC-сервера."""
    target = f"127.0.0.1:{settings.GRPC_PORT}"

    try:
        async with grpc.aio.insecure_channel(
            target,
        ) as channel:
            stub = health_pb2_grpc.HealthStub(
                channel,
            )

            response: health_pb2.HealthCheckResponse = await stub.Check(
                health_pb2.HealthCheckRequest(
                    service=service,
                ),
                timeout=timeout,
            )

            return bool(response.status == health_pb2.HealthCheckResponse.SERVING)

    except grpc.aio.AioRpcError:
        return False


def main() -> int:
    """Возвращает exit code для Docker Healthcheck."""
    parser = argparse.ArgumentParser(
        description="AI Service gRPC Healthcheck",
    )

    parser.add_argument(
        "--service",
        choices=(
            "liveness",
            "readiness",
        ),
        default="readiness",
    )

    parser.add_argument(
        "--timeout",
        type=float,
        default=2.0,
    )

    args = parser.parse_args()

    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("Timeout must be positive and finite")

    healthy = asyncio.run(
        check_health(
            service=args.service,
            timeout=args.timeout,
        )
    )

    return 0 if healthy else 1


if __name__ == "__main__":
    raise SystemExit(main())
