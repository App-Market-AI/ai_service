import grpc
import pytest
from ai.v1 import (
    ai_execution_pb2,
    ai_execution_pb2_grpc,
)

pytestmark = pytest.mark.contract


def test_execution_service_descriptor():
    """Проверяет наличие внутреннего Execution API."""
    descriptor = ai_execution_pb2.DESCRIPTOR

    assert descriptor.package == "ai.v1"

    assert "AIExecutionService" in descriptor.services_by_name


def test_execution_service_methods():
    """Проверяет управляющие RPC исполнительного сервиса."""
    service = ai_execution_pb2.DESCRIPTOR.services_by_name["AIExecutionService"]

    assert set(service.methods_by_name) >= {
        "ClaimResearch",
        "HeartbeatBatch",
    }


@pytest.mark.parametrize(
    "method_name",
    [
        "ClaimResearch",
        "HeartbeatBatch",
    ],
)
def test_execution_methods_are_unary(method_name):
    """Проверяет тип управляющих RPC."""
    service = ai_execution_pb2.DESCRIPTOR.services_by_name["AIExecutionService"]

    method = service.methods_by_name[method_name]

    assert not method.client_streaming
    assert not method.server_streaming


def test_claim_request_serialization():
    """Проверяет сериализацию команды Claim."""
    request = ai_execution_pb2.ClaimResearchRequest(
        worker_id="worker-test",
        claim_request_id=("00000000-0000-4000-8000-000000000001"),
        max_n=5,
        wait_ms=5000,
    )

    restored = ai_execution_pb2.ClaimResearchRequest.FromString(
        request.SerializeToString(),
    )

    assert restored == request


def test_heartbeat_timestamp_presence():
    """Различает отсутствующую Lease и заданную дату."""
    result = ai_execution_pb2.HeartbeatResult()

    assert not result.HasField("lease_until")

    result.lease_until.seconds = 100

    assert result.HasField("lease_until")


@pytest.mark.asyncio
async def test_execution_stub_creation():
    """Проверяет создание внутреннего gRPC-клиента."""
    async with grpc.aio.insecure_channel(
        "127.0.0.1:40003",
    ) as channel:
        stub = ai_execution_pb2_grpc.AIExecutionServiceStub(
            channel,
        )

        assert callable(stub.ClaimResearch)
        assert callable(stub.HeartbeatBatch)
