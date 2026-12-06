import asyncio
import multiprocessing
import os
import signal
import traceback
from dataclasses import dataclass
from queue import Empty
from typing import Any
from uuid import UUID, uuid4

from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.execution import (
    build_claim,
    create_claim_adapter,
    execute_claim,
    open_execution_pool,
)
from tests.helpers.postgres_migrations import (
    connect_database,
)


@dataclass(frozen=True, slots=True)
class ProcessClaimRequest:
    """Описывает команду Claim для дочернего процесса."""

    database: str
    password: str
    worker_id: str
    max_n: int = 1
    claim_request_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ProcessAssignment:
    """Содержит назначение, полученное дочерним процессом."""

    run_id: UUID
    tenant_id: int
    worker_id: str
    attempt: int
    fence: int


@dataclass(frozen=True, slots=True)
class ProcessClaimResult:
    """Содержит результат выполнения Claim в отдельном процессе."""

    pid: int
    worker_id: str
    assignments: tuple[ProcessAssignment, ...]
    error: str | None = None


async def execute_process_claim(
    request: ProcessClaimRequest,
    barrier: Any,
) -> ProcessClaimResult:
    """Выполняет Claim через независимый PostgreSQL Pool."""
    async with open_execution_pool(
        database=request.database,
        role=PostgresRuntimeRole.CLAIM,
        password=request.password,
        pool_size=1,
    ) as postgres:
        adapter = create_claim_adapter(postgres)

        claim_request = build_claim(
            worker_id=request.worker_id,
            max_n=request.max_n,
            claim_request_id=request.claim_request_id,
        )

        # Все процессы начинают Claim после создания пулов.
        await asyncio.to_thread(
            barrier.wait,
            30,
        )

        response = await execute_claim(
            adapter,
            claim_request,
        )

        assignments = tuple(
            ProcessAssignment(
                run_id=assignment.run_id,
                tenant_id=assignment.tenant_id,
                worker_id=assignment.worker_id,
                attempt=assignment.attempt,
                fence=assignment.fence,
            )
            for assignment in response.assignments
        )

        return ProcessClaimResult(
            pid=os.getpid(),
            worker_id=request.worker_id,
            assignments=assignments,
        )


def claim_process_entrypoint(
    request: ProcessClaimRequest,
    barrier: Any,
    result_queue: Any,
) -> None:
    """Запускает независимый Event Loop для дочернего процесса."""
    try:
        result = asyncio.run(
            execute_process_claim(
                request,
                barrier,
            )
        )

    except BaseException:  # noqa: BLE001
        result = ProcessClaimResult(
            pid=os.getpid(),
            worker_id=request.worker_id,
            assignments=(),
            error=traceback.format_exc(),
        )

    result_queue.put(result)


def run_claim_processes(
    requests: tuple[ProcessClaimRequest, ...],
    *,
    timeout: float = 60,
) -> tuple[ProcessClaimResult, ...]:
    """Запускает конкурентный Claim в независимых процессах."""
    if not requests:
        raise ValueError("Process requests are required")

    context = multiprocessing.get_context("spawn")

    result_queue = context.Queue()

    barrier = context.Barrier(
        len(requests),
    )

    processes = []

    results: list[ProcessClaimResult] = []

    try:
        for request in requests:
            process = context.Process(
                target=claim_process_entrypoint,
                args=(
                    request,
                    barrier,
                    result_queue,
                ),
                name=f"scheduler-{request.worker_id}",
            )

            process.start()

            processes.append(process)

        for _ in requests:
            try:
                result = result_queue.get(
                    timeout=timeout,
                )

            except Empty as exc:
                raise TimeoutError(
                    "Scheduler process result timeout",
                ) from exc

            results.append(result)

        for process in processes:
            process.join(timeout=5)

            if process.is_alive():
                raise TimeoutError(
                    f"Process did not terminate: {process.name}",
                )

            if process.exitcode != 0:
                raise RuntimeError(
                    f"Process failed: {process.name}; exitcode={process.exitcode}",
                )

        errors = [result.error for result in results if result.error is not None]

        if errors:
            raise AssertionError(
                "\n\n".join(errors),
            )

        return tuple(results)

    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()

            process.join(timeout=5)

            if process.is_alive():
                process.kill()

                process.join(timeout=5)

            process.close()

        result_queue.close()

        result_queue.join_thread()


async def execute_concurrent_claims(
    requests: tuple[ProcessClaimRequest, ...],
    *,
    timeout: float = 60,
) -> tuple[ProcessClaimResult, ...]:
    """Ожидает завершения процессов без блокировки Event Loop."""
    return await asyncio.to_thread(
        run_claim_processes,
        requests,
        timeout=timeout,
    )


async def execute_claim_and_wait(
    request: ProcessClaimRequest,
    result_queue: Any,
) -> None:
    """Получает исследование и ожидает аварийного завершения процесса."""
    async with open_execution_pool(
        database=request.database,
        role=PostgresRuntimeRole.CLAIM,
        password=request.password,
        pool_size=1,
    ) as postgres:
        adapter = create_claim_adapter(postgres)

        response = await execute_claim(
            adapter,
            build_claim(
                worker_id=request.worker_id,
                max_n=request.max_n,
                claim_request_id=request.claim_request_id,
            ),
        )

        result = ProcessClaimResult(
            pid=os.getpid(),
            worker_id=request.worker_id,
            assignments=tuple(
                ProcessAssignment(
                    run_id=assignment.run_id,
                    tenant_id=assignment.tenant_id,
                    worker_id=assignment.worker_id,
                    attempt=assignment.attempt,
                    fence=assignment.fence,
                )
                for assignment in response.assignments
            ),
        )

        result_queue.put(result)

        # Имитируем выполнение исследования.
        # Процесс будет принудительно завершён родителем.
        await asyncio.Event().wait()


def crash_worker_entrypoint(
    request: ProcessClaimRequest,
    result_queue: Any,
) -> None:
    """Запускает Worker для проверки аварийного завершения."""
    try:
        asyncio.run(
            execute_claim_and_wait(
                request,
                result_queue,
            )
        )

    except BaseException:  # noqa: BLE001
        result_queue.put(
            ProcessClaimResult(
                pid=os.getpid(),
                worker_id=request.worker_id,
                assignments=(),
                error=traceback.format_exc(),
            )
        )


def claim_and_kill_worker(
    request: ProcessClaimRequest,
    *,
    timeout: float = 30,
) -> ProcessClaimResult:
    """Принудительно завершает Worker после успешного Claim."""
    context = multiprocessing.get_context("spawn")

    result_queue = context.Queue()

    process = context.Process(
        target=crash_worker_entrypoint,
        args=(
            request,
            result_queue,
        ),
        name=f"crash-worker-{request.worker_id}",
    )

    process.start()

    try:
        try:
            result = result_queue.get(
                timeout=timeout,
            )

        except Empty as exc:
            raise TimeoutError(
                "Worker claim timeout",
            ) from exc

        if result.error is not None:
            raise AssertionError(result.error)

        if not result.assignments:
            raise AssertionError(
                "Worker did not receive an assignment",
            )

        if not process.is_alive():
            raise AssertionError(
                "Worker terminated before crash simulation",
            )

        process.kill()

        process.join(timeout=5)

        if process.is_alive():
            raise TimeoutError(
                "Worker process did not terminate",
            )

        assert process.exitcode == -signal.SIGKILL

        return result

    finally:
        if process.is_alive():
            process.kill()
            process.join(timeout=5)

        if not process.is_alive():
            process.close()

        result_queue.close()
        result_queue.join_thread()


async def execute_claim_and_kill_worker(
    request: ProcessClaimRequest,
    *,
    timeout: float = 30,
) -> ProcessClaimResult:
    """Выполняет сценарий аварии без блокировки Event Loop."""
    return await asyncio.to_thread(
        claim_and_kill_worker,
        request,
        timeout=timeout,
    )


async def execute_uncommitted_transaction(
    database: str,
    tenant_id: int,
    result_queue: Any,
) -> None:
    """Удерживает незавершённую транзакцию до остановки процесса."""
    connection = await connect_database(database)

    try:
        async with connection.transaction():
            backend_pid = await connection.fetchval("SELECT pg_backend_pid()")

            row = await connection.fetchrow(
                """
                UPDATE public.ai_tenant_capacity
                SET virtual_runtime = virtual_runtime + 100
                WHERE tenant_id = $1
                RETURNING virtual_runtime
                """,
                tenant_id,
            )

            if row is None:
                raise RuntimeError(
                    "Test tenant does not exist",
                )

            result_queue.put(
                {
                    "pid": os.getpid(),
                    "backend_pid": backend_pid,
                    "virtual_runtime": row["virtual_runtime"],
                    "error": None,
                }
            )

            await asyncio.Event().wait()

    finally:
        await connection.close()


def uncommitted_transaction_entrypoint(
    database: str,
    tenant_id: int,
    result_queue: Any,
) -> None:
    """Запускает транзакцию в отдельном процессе."""
    try:
        asyncio.run(
            execute_uncommitted_transaction(
                database,
                tenant_id,
                result_queue,
            )
        )

    except BaseException:  # noqa: BLE001
        result_queue.put(
            {
                "error": traceback.format_exc(),
            }
        )


def kill_uncommitted_transaction(
    database: str,
    tenant_id: int,
    *,
    timeout: float = 30,
) -> dict[str, Any]:
    """Останавливает процесс до фиксации PostgreSQL-транзакции."""
    context = multiprocessing.get_context("spawn")

    result_queue = context.Queue()

    process = context.Process(
        target=uncommitted_transaction_entrypoint,
        args=(
            database,
            tenant_id,
            result_queue,
        ),
        name=f"uncommitted-{uuid4().hex}",
    )

    process.start()

    try:
        try:
            result = result_queue.get(
                timeout=timeout,
            )

        except Empty as exc:
            raise TimeoutError(
                "Uncommitted transaction timeout",
            ) from exc

        if result["error"] is not None:
            raise AssertionError(result["error"])

        assert process.is_alive()

        process.kill()

        process.join(timeout=5)

        assert not process.is_alive()
        assert process.exitcode == -signal.SIGKILL

        return result

    finally:
        if process.is_alive():
            process.kill()
            process.join(timeout=5)

        if not process.is_alive():
            process.close()

        result_queue.close()
        result_queue.join_thread()


async def execute_and_kill_transaction(
    database: str,
    tenant_id: int,
) -> dict[str, Any]:
    """Проверяет аварийное завершение незавершённой транзакции."""
    return await asyncio.to_thread(
        kill_uncommitted_transaction,
        database,
        tenant_id,
    )


async def assert_capacity_consistency(
    connection: Any,
) -> None:
    """Сравнивает Capacity Counters с фактическими состояниями Run."""
    tenants = await connection.fetch(
        """
        SELECT
            capacity.tenant_id,

            capacity.pending_runs,
            capacity.active_runs,

            COUNT(run.run_id) FILTER (
                WHERE run.status = 'accepted'
            ) AS actual_pending_runs,

            COUNT(run.run_id) FILTER (
                WHERE run.status = 'running'
            ) AS actual_active_runs

        FROM public.ai_tenant_capacity AS capacity

        LEFT JOIN public.ai_research_runs AS run
            ON run.tenant_id = capacity.tenant_id

        GROUP BY
            capacity.tenant_id,
            capacity.pending_runs,
            capacity.active_runs
        """
    )

    for tenant in tenants:
        assert tenant["pending_runs"] == tenant["actual_pending_runs"], dict(tenant)

        assert tenant["active_runs"] == tenant["actual_active_runs"], dict(tenant)

    shards = await connection.fetch(
        """
        SELECT
            shard.shard_id,

            shard.pending_runs,
            shard.active_runs,

            COALESCE(
                SUM(tenant.pending_runs),
                0
            ) AS actual_pending_runs,

            COALESCE(
                SUM(tenant.active_runs),
                0
            ) AS actual_active_runs

        FROM public.ai_capacity_shard AS shard

        LEFT JOIN public.ai_tenant_capacity AS tenant
            ON tenant.shard_id = shard.shard_id

        GROUP BY
            shard.shard_id,
            shard.pending_runs,
            shard.active_runs
        """
    )

    for shard in shards:
        assert shard["pending_runs"] == shard["actual_pending_runs"], dict(shard)

        assert shard["active_runs"] == shard["actual_active_runs"], dict(shard)
