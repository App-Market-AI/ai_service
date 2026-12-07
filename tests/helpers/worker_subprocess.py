import asyncio
import json
import os
import re
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from cryptography.hazmat.primitives import serialization

from tests.helpers.service_authentication import (
    TestServiceCredentials,
)

_TEXT_LOG_EVENT_PATTERN = re.compile(
    r"\[\s*[a-zA-Z]+\s*\]\s+(?P<event>[a-zA-Z0-9_.-]+)",
)


def extract_log_event(line: str) -> str | None:
    """Извлекает название события из JSON или текстового лога."""
    try:
        record = json.loads(line)

    except json.JSONDecodeError:
        match = _TEXT_LOG_EVENT_PATTERN.search(line)

        if match is None:
            return None

        return match.group("event")

    if not isinstance(record, dict):
        return None

    event = record.get("event")

    if not isinstance(event, str):
        return None

    return event


@dataclass(frozen=True, slots=True)
class WorkerProcess:
    """Предоставляет управление изолированным E2E Worker."""

    process: asyncio.subprocess.Process

    control_directory: Path

    log_path: Path

    def read_logs(self) -> str:
        """Возвращает диагностические логи Worker."""
        if not self.log_path.exists():
            return ""

        return self.log_path.read_text(
            encoding="utf-8",
            errors="replace",
        )

    def ensure_running(self) -> None:
        """Проверяет, что Worker не завершился преждевременно."""
        if self.process.returncode is not None:
            raise AssertionError(
                "Worker unexpectedly exited with code "
                f"{self.process.returncode}\n"
                f"{self.read_logs()}",
            )

    async def wait_pipeline_started(
        self,
    ) -> dict:
        """Ожидает запуска исследовательского Pipeline."""
        started_path = self.control_directory / "pipeline-started.json"

        async with asyncio.timeout(20):
            while True:
                self.ensure_running()

                if started_path.exists():
                    try:
                        return json.loads(
                            started_path.read_text(
                                encoding="utf-8",
                            ),
                        )

                    except json.JSONDecodeError:
                        # Worker ещё может записывать файл.
                        pass

                await asyncio.sleep(0.05)

    def release_pipeline(self) -> None:
        """Разрешает Pipeline завершить исследование."""
        (self.control_directory / "pipeline-release").touch()

    def request_shutdown(self) -> None:
        """Запрашивает штатное завершение Worker."""
        self.ensure_running()

        self.process.send_signal(
            signal.SIGTERM,
        )

    async def kill(self) -> int:
        """Аварийно завершает Worker без Graceful Shutdown."""
        self.ensure_running()

        try:
            os.killpg(
                self.process.pid,
                signal.SIGKILL,
            )

        except ProcessLookupError:
            pass

        async with asyncio.timeout(5):
            return await self.process.wait()

    async def wait_log_event(
        self,
        event_name: str,
        *,
        timeout_seconds: float = 10,
    ) -> None:
        """Ожидает появления указанного события в логах Worker."""
        try:
            async with asyncio.timeout(timeout_seconds):
                while True:
                    for line in self.read_logs().splitlines():
                        if extract_log_event(line) == event_name:
                            return

                    self.ensure_running()

                    await asyncio.sleep(0.05)
        except TimeoutError:
            raise AssertionError(
                f"Worker event was not received: {event_name}\n{self.read_logs()}",
            ) from None

    async def wait_shutdown(self) -> dict:
        """Ожидает завершения Worker и проверяет его отчёт."""
        try:
            async with asyncio.timeout(20):
                returncode = await self.process.wait()

        except TimeoutError:
            raise AssertionError(
                f"Worker shutdown timeout\n{self.read_logs()}",
            ) from None

        if returncode != 0:
            raise AssertionError(
                f"Worker failed with code {returncode}\n{self.read_logs()}",
            )

        report_path = self.control_directory / "worker-report.json"

        if not report_path.exists():
            raise AssertionError(
                f"Worker shutdown report is missing\n{self.read_logs()}",
            )

        return json.loads(
            report_path.read_text(
                encoding="utf-8",
            ),
        )


def resolve_worker_root() -> Path:
    """Определяет расположение исходного кода AI Worker."""
    configured_path = os.getenv(
        "AI_WORKER_PROJECT_PATH",
    )

    if configured_path:
        worker_root = (
            Path(
                configured_path,
            )
            .expanduser()
            .resolve()
        )

    else:
        ai_service_root = Path(__file__).resolve().parents[2]

        worker_root = ai_service_root.parent / "ai_worker"

    runner_path = worker_root / "tests" / "e2e" / "worker_runner.py"

    if not runner_path.is_file():
        raise RuntimeError(
            f"AI Worker E2E runner is missing: {runner_path}",
        )

    return worker_root


def prepare_worker_credentials(
    *,
    credentials: TestServiceCredentials,
    directory: Path,
    worker_id: str = "worker-01",
) -> tuple[Path, Path]:
    """Подготавливает независимые credentials указанного Worker."""
    ca_path = directory / "ca-certificate.pem"

    ca_path.write_bytes(
        credentials.ca_certificate,
    )

    private_key_path = directory / "worker-private-key.pem"

    private_key = credentials.get_worker_private_key(
        worker_id,
    )

    private_key_path.write_bytes(
        private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=(serialization.NoEncryption()),
        ),
    )

    private_key_path.chmod(0o600)

    return ca_path, private_key_path


@asynccontextmanager
async def start_worker_process(
    *,
    credentials: TestServiceCredentials,
    directory: Path,
    grpc_port: int,
    run_id: UUID,
    mode: str,
    worker_id: str = "worker-01",
    heartbeat_interval: float = 0.25,
    retry_base_delay: float = 0.1,
    finalization_rpc_timeout: float = 3,
    finalization_total_timeout: float = 10,
) -> AsyncIterator[WorkerProcess]:
    """Запускает Worker в независимом Python-окружении."""
    directory.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

    worker_root = resolve_worker_root()

    generated_directory = worker_root / "src" / "generated"

    required_contracts = (
        generated_directory / "ai" / "v1" / "ai_execution_pb2.py",
        generated_directory / "ai" / "v1" / "ai_execution_pb2_grpc.py",
        generated_directory / "ai" / "v1" / "ai_service_pb2.py",
    )

    for contract_path in required_contracts:
        if not contract_path.is_file():
            raise RuntimeError(
                f"AI Worker generated contract is missing: {contract_path}. "
                "Run 'make contracts-regenerate' in ai_worker.",
            )

    ca_path, private_key_path = prepare_worker_credentials(
        credentials=credentials,
        directory=directory,
        worker_id=worker_id,
    )

    log_path = directory / "worker.log"

    # Не передаём Worker конфигурацию и credentials AI Service.
    environment = {
        key: value
        for key, value in os.environ.items()
        if key
        in {
            "PATH",
            "HOME",
            "LANG",
            "LC_ALL",
            "LC_CTYPE",
            "USER",
            "LOGNAME",
            "TMPDIR",
        }
    }

    environment.update(
        {
            "APP_ENV": "testing",
            "PYTHONUNBUFFERED": "1",
            "PYTHONPATH": os.pathsep.join(
                (
                    str(worker_root),
                    str(worker_root / "src" / "generated"),
                ),
            ),
        },
    )

    # Можно указать непосредственно Python из Poetry-окружения
    # Worker, исключив промежуточный процесс Poetry.
    python_executable = os.getenv(
        "AI_WORKER_PYTHON",
    )

    command = [python_executable] if python_executable else ["poetry", "run", "python"]

    command.extend(
        [
            "-m",
            "tests.e2e.worker_runner",
            "--host",
            "127.0.0.1",
            "--port",
            str(grpc_port),
            "--ca-certificate",
            str(ca_path),
            "--private-key",
            str(private_key_path),
            "--run-id",
            str(run_id),
            "--mode",
            mode,
            "--control-directory",
            str(directory),
            "--heartbeat-interval",
            str(heartbeat_interval),
            "--retry-base-delay",
            str(retry_base_delay),
            "--finalization-rpc-timeout",
            str(finalization_rpc_timeout),
            "--finalization-total-timeout",
            str(finalization_total_timeout),
            "--worker-id",
            worker_id,
            "--key-id",
            credentials.get_worker_key_id(worker_id),
        ],
    )

    with log_path.open("wb") as log_file:
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=worker_root,
            env=environment,
            stdout=log_file,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )

        worker = WorkerProcess(
            process=process,
            control_directory=directory,
            log_path=log_path,
        )

        try:
            yield worker

        finally:
            if process.returncode is None:
                try:
                    os.killpg(
                        process.pid,
                        signal.SIGTERM,
                    )

                except ProcessLookupError:
                    pass

                try:
                    async with asyncio.timeout(20):
                        await process.wait()

                except TimeoutError:
                    try:
                        os.killpg(
                            process.pid,
                            signal.SIGKILL,
                        )

                    except ProcessLookupError:
                        pass

                    await process.wait()
