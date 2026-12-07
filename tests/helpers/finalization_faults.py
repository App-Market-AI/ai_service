import asyncio
from dataclasses import dataclass, field
from enum import StrEnum

import grpc
from ai.v1 import ai_execution_pb2
from pytest import MonkeyPatch

from src.presentation.grpc.servicers.ai_execution import (
    AIExecutionServicer,
)


class FinalizationFaultMode(StrEnum):
    """Определяет сценарий сбоя после применения финализации."""

    DROP_FIRST_RESPONSE = "drop_first_response"

    DELAY_FIRST_RESPONSE = "delay_first_response"

    DROP_RESPONSE_AFTER_DELAY = "drop_response_after_delay"


@dataclass(frozen=True, slots=True)
class FinalizationCall:
    """Хранит параметры фактически полученного RPC."""

    run_id: str

    tenant_id: str

    worker_id: str

    fence: int

    request_id: str

    serialized_request: bytes


@dataclass(slots=True)
class FinalizationFaultInjector:
    """Управляет внедрением сбоя после PostgreSQL COMMIT."""

    mode: FinalizationFaultMode

    expected_run_id: str

    calls: list[FinalizationCall] = field(
        default_factory=list,
    )

    responses: list[ai_execution_pb2.CompleteResearchResponse] = field(
        default_factory=list,
    )

    committed: asyncio.Event = field(
        default_factory=asyncio.Event,
    )

    release_response: asyncio.Event = field(
        default_factory=asyncio.Event,
    )

    replay_received: asyncio.Event = field(
        default_factory=asyncio.Event,
    )

    heartbeat_lease_lost: asyncio.Event = field(
        default_factory=asyncio.Event,
    )

    injected_faults: int = 0

    @property
    def call_count(self) -> int:
        """Возвращает количество полученных команд."""
        return len(self.calls)

    def record_call(
        self,
        request: ai_execution_pb2.CompleteResearchRequest,
    ) -> None:
        """Сохраняет неизменяемую копию параметров команды."""
        context = request.context

        self.calls.append(
            FinalizationCall(
                run_id=context.run_id,
                tenant_id=context.tenant_id,
                worker_id=context.worker_id,
                fence=context.fence,
                request_id=context.finalization_request_id,
                serialized_request=request.SerializeToString(
                    deterministic=True,
                ),
            ),
        )

    async def wait_committed(
        self,
        timeout_seconds: float = 15,
    ) -> None:
        """Ожидает успешного завершения серверной транзакции."""
        async with asyncio.timeout(timeout_seconds):
            await self.committed.wait()

    async def wait_replay(
        self,
        timeout_seconds: float = 15,
    ) -> None:
        """Ожидает повторного запроса финализации."""
        async with asyncio.timeout(timeout_seconds):
            await self.replay_received.wait()

    async def wait_heartbeat_lease_lost(
        self,
        timeout_seconds: float = 15,
    ) -> None:
        """Ожидает серверного отказа в продлении Lease."""
        async with asyncio.timeout(timeout_seconds):
            await self.heartbeat_lease_lost.wait()


def install_finalization_fault(
    monkeypatch: MonkeyPatch,
    injector: FinalizationFaultInjector,
) -> None:
    """Устанавливает контролируемый сбой в gRPC-обработчик."""
    original_complete = AIExecutionServicer.CompleteResearch

    original_heartbeat = AIExecutionServicer.HeartbeatBatch

    async def complete(
        servicer: AIExecutionServicer,
        request: ai_execution_pb2.CompleteResearchRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_execution_pb2.CompleteResearchResponse:
        """Имитирует потерю либо задержку ответа после COMMIT."""
        if request.context.run_id != injector.expected_run_id:
            return await original_complete(
                servicer,
                request,
                context,
            )

        injector.record_call(request)

        call_number = injector.call_count

        response = await original_complete(
            servicer,
            request,
            context,
        )

        response_copy = ai_execution_pb2.CompleteResearchResponse()

        response_copy.CopyFrom(response)

        injector.responses.append(response_copy)

        if call_number > 1:
            injector.replay_received.set()

            return response

        if response.result.status != (ai_execution_pb2.FINALIZATION_STATUS_APPLIED):
            return response

        injector.committed.set()

        if injector.mode in {
            FinalizationFaultMode.DELAY_FIRST_RESPONSE,
            FinalizationFaultMode.DROP_RESPONSE_AFTER_DELAY,
        }:
            await injector.release_response.wait()

        if injector.mode in {
            FinalizationFaultMode.DROP_FIRST_RESPONSE,
            FinalizationFaultMode.DROP_RESPONSE_AFTER_DELAY,
        }:
            injector.injected_faults += 1

            await context.abort(
                grpc.StatusCode.UNAVAILABLE,
                "Injected post-commit transport failure",
            )

        return response

    async def heartbeat(
        servicer: AIExecutionServicer,
        request: ai_execution_pb2.HeartbeatBatchRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_execution_pb2.HeartbeatBatchResponse:
        """Отслеживает потерю владения после финализации."""
        response = await original_heartbeat(
            servicer,
            request,
            context,
        )

        for result in response.results:
            if (
                result.run_id == injector.expected_run_id
                and result.status == ai_execution_pb2.HEARTBEAT_STATUS_LEASE_LOST
            ):
                injector.heartbeat_lease_lost.set()

        return response

    monkeypatch.setattr(
        AIExecutionServicer,
        "CompleteResearch",
        complete,
    )

    monkeypatch.setattr(
        AIExecutionServicer,
        "HeartbeatBatch",
        heartbeat,
    )
