import asyncio
import os
import signal
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from tests.helpers.worker_subprocess import extract_log_event


@dataclass(slots=True)
class SweeperProcess:
    """Представляет запущенный процесс Maintenance Sweeper."""

    process: asyncio.subprocess.Process

    log_path: Path

    def read_logs(self) -> str:
        """Возвращает накопленные логи Sweeper."""
        if not self.log_path.exists():
            return ""

        return self.log_path.read_text(
            encoding="utf-8",
            errors="replace",
        )

    def ensure_running(self) -> None:
        """Проверяет, что Sweeper не завершился преждевременно."""
        if self.process.returncode is not None:
            raise RuntimeError(
                "Sweeper unexpectedly exited with code "
                f"{self.process.returncode}\n"
                f"{self.read_logs()}",
            )

    async def wait_log_event(
        self,
        event: str,
        *,
        timeout_seconds: float = 15.0,
    ) -> None:
        """Ожидает появления указанного структурированного события."""
        try:
            async with asyncio.timeout(timeout_seconds):
                while True:
                    for line in self.read_logs().splitlines():
                        if extract_log_event(line) == event:
                            return

                    if self.process.returncode is not None:
                        raise RuntimeError(
                            f"Sweeper exited before event {event}. "
                            f"Exit code: {self.process.returncode}\n"
                            f"{self.read_logs()}",
                        )

                    await asyncio.sleep(0.05)

        except TimeoutError as error:
            raise AssertionError(
                f"Sweeper event was not received: {event}\n{self.read_logs()}",
            ) from error

    async def terminate(
        self,
        *,
        timeout_seconds: float = 15.0,
    ) -> int:
        """Отправляет SIGTERM и ожидает завершения процесса."""
        if self.process.returncode is None:
            try:
                os.killpg(
                    self.process.pid,
                    signal.SIGTERM,
                )

            except ProcessLookupError:
                pass

        async with asyncio.timeout(timeout_seconds):
            return await self.process.wait()

    async def kill(self) -> None:
        """Принудительно завершает оставшийся тестовый процесс."""
        if self.process.returncode is not None:
            return

        try:
            os.killpg(
                self.process.pid,
                signal.SIGKILL,
            )

        except ProcessLookupError:
            pass

        await self.process.wait()

    async def close(self) -> None:
        """Гарантирует освобождение ресурсов тестового процесса."""
        if self.process.returncode is not None:
            return

        try:
            await self.terminate()

        except TimeoutError:
            await self.kill()


async def start_sweeper_process(
    *,
    project_root: Path,
    log_path: Path,
    environment: Mapping[str, str],
) -> SweeperProcess:
    """Запускает настоящий Sweeper в изолированном окружении."""
    project_root = project_root.resolve()

    log_path = log_path.resolve()

    log_path.parent.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

    allowed_environment = {
        "PATH",
        "HOME",
        "LANG",
        "LC_ALL",
        "TZ",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    }

    process_environment = {
        key: value for key, value in os.environ.items() if key in allowed_environment
    }

    process_environment.update(
        {
            "PYTHONUNBUFFERED": "1",
            "PYTHONPATH": os.pathsep.join(
                (
                    str(project_root),
                    str(project_root / "src" / "generated"),
                ),
            ),
        },
    )

    process_environment.update(
        environment,
    )

    with log_path.open("wb") as log_file:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "src.main_sweeper",
            cwd=log_path.parent,
            env=process_environment,
            stdout=log_file,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )

    return SweeperProcess(
        process=process,
        log_path=log_path,
    )
