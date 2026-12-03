import atexit
import copy
import logging
import logging.handlers
import os
import queue
import socket
import sys
import threading
from pathlib import Path
from typing import Any, cast

import structlog
from structlog.typing import EventDict

from src.observability.context import get_log_context
from src.observability.redaction import SecretRedactor

_runtime: LoggingRuntime | None = None

_runtime_lock = threading.RLock()

_loggers: dict[str, Any] = {}


def _instance_id() -> str:
    """Возвращает идентификатор экземпляра процесса."""
    return f"{socket.gethostname()}.{os.getpid()}"


def _resolve_filename(
    filename: str,
    per_process: bool,
) -> str:
    """Формирует имя файла логов отдельного процесса."""
    path = Path(filename)

    if path.name != filename:
        raise ValueError("Log filename must not contain directory paths")

    if not per_process:
        return filename

    return f"{path.stem}.{_instance_id()}{path.suffix}"


class ServiceMetadataProcessor:
    """Добавляет служебную информацию приложения."""

    def __init__(
        self,
        *,
        service: str,
        service_version: str,
        environment: str,
        process_role: str,
        instance_id: str,
    ) -> None:
        self._metadata = {
            "service": service,
            "service_version": service_version,
            "environment": environment,
            "process_role": process_role,
            "instance_id": instance_id,
        }

    def __call__(
        self,
        logger: Any,
        method_name: str,
        event_dict: EventDict,
    ) -> EventDict:
        """Добавляет доверенные метаданные процесса."""
        event_dict.update(self._metadata)

        return event_dict


def _extract_exception_type(
    logger: Any,
    method_name: str,
    event_dict: EventDict,
) -> EventDict:
    """Сохраняет тип исключения без чувствительного сообщения."""
    exc_info = event_dict.pop(
        "exc_info",
        None,
    )

    if exc_info is True:
        exc_info = sys.exc_info()

    if isinstance(exc_info, BaseException):
        event_dict["error_type"] = type(exc_info).__name__

    elif isinstance(exc_info, tuple) and exc_info:
        exception_type = exc_info[0]

        if isinstance(exception_type, type):
            event_dict["error_type"] = exception_type.__name__

    event_dict.pop("exception", None)
    event_dict.pop("stack_info", None)
    event_dict.pop("stack", None)

    return event_dict


def _foreign_log_processor(
    logger: Any,
    method_name: str,
    event_dict: EventDict,
) -> EventDict:
    """Обрабатывает записи стандартного logging без сырых сообщений."""
    record = event_dict.get("_record")

    event_dict["event"] = "stdlib_log"

    event_dict.update(
        get_log_context(),
    )

    if record is not None and record.exc_info:
        event_dict["exc_info"] = record.exc_info

    return event_dict


class SafeQueueHandler(logging.handlers.QueueHandler):
    """Помещает в очередь только подготовленные безопасные записи."""

    def __init__(
        self,
        log_queue: queue.Queue[logging.LogRecord],
    ) -> None:
        super().__init__(log_queue)

        self.dropped = 0
        self.accepting = True

    def prepare(
        self,
        record: logging.LogRecord,
    ) -> logging.LogRecord:
        """Форматирует запись до её передачи другому потоку."""
        message = self.format(record)

        prepared = copy.copy(record)

        prepared.msg = message
        prepared.message = message

        prepared.args = None
        prepared.exc_info = None
        prepared.exc_text = None
        prepared.stack_info = None

        # Создаём новую запись без дополнительных
        # произвольных атрибутов исходного LogRecord.
        return logging.LogRecord(
            name=prepared.name,
            level=prepared.levelno,
            pathname="",
            lineno=0,
            msg=message,
            args=(),
            exc_info=None,
        )

    def enqueue(
        self,
        record: logging.LogRecord,
    ) -> None:
        """Добавляет запись в очередь без блокирующего ожидания."""
        if not self.accepting:
            self.dropped += 1
            return

        try:
            self.queue.put_nowait(record)

        except queue.Full:
            self.dropped += 1

    def handleError(
        self,
        record: logging.LogRecord,
    ) -> None:
        """Учитывает ошибку обработки без вывода исходной записи."""
        self.dropped += 1

    def stop_accepting(self) -> None:
        """Запрещает добавление новых записей."""
        self.acquire()

        try:
            self.accepting = False

        finally:
            self.release()


class LoggingRuntime:
    """Управляет очередью и фоновым потоком записи логов."""

    def __init__(
        self,
        *,
        log_queue: queue.Queue[logging.LogRecord],
        queue_handler: SafeQueueHandler,
        handlers: list[logging.Handler],
    ) -> None:
        self.queue = log_queue
        self.queue_handler = queue_handler
        self.handlers = handlers

        self.previous_handlers: list[logging.Handler] = []

        self.previous_level = logging.NOTSET

        self._stop_requested = threading.Event()
        self._stopped = threading.Event()

        self._thread = threading.Thread(
            target=self._consume,
            name="ai-logging-listener",
            daemon=True,
        )

    def start(self) -> None:
        """Запускает фоновую обработку логов."""
        self._thread.start()

    def _consume(self) -> None:
        """Обрабатывает записи до завершения работы очереди."""
        try:
            while True:
                if self._stop_requested.is_set() and self.queue.empty():
                    break

                try:
                    record = self.queue.get(
                        timeout=0.1,
                    )

                except queue.Empty:
                    continue

                try:
                    for handler in self.handlers:
                        if record.levelno >= handler.level:
                            try:
                                handler.handle(record)

                            except Exception:  # noqa: BLE001, S112
                                # Не вызываем logging повторно,
                                # чтобы не получить рекурсию.
                                continue

                finally:
                    self.queue.task_done()

        finally:
            for handler in self.handlers:
                try:
                    handler.flush()
                    handler.close()

                except Exception:  # noqa: BLE001, S110
                    pass

            self._stopped.set()

    def stop(
        self,
        timeout: float,
    ) -> bool:
        """Запрашивает остановку и ограниченно ожидает её завершения."""
        self.queue_handler.stop_accepting()

        self._stop_requested.set()

        return self._stopped.wait(timeout)

    @property
    def stopped(self) -> bool:
        """Проверяет завершение фонового потока."""
        return self._stopped.is_set()


def _build_handlers(
    *,
    output: str,
    level: str,
    log_dir: str | Path,
    filename: str,
    per_process: bool,
    backup_days: int,
) -> list[logging.Handler]:
    """Создаёт обработчики безопасных строк логирования."""
    handlers: list[logging.Handler] = []

    formatter = logging.Formatter(
        "%(message)s",
    )

    if output in {"stdout", "both"}:
        stream_handler = logging.StreamHandler(
            sys.stdout,
        )

        stream_handler.setLevel(level)
        stream_handler.setFormatter(formatter)

        handlers.append(stream_handler)

    if output in {"file", "both"}:
        directory = Path(log_dir)

        directory.mkdir(
            parents=True,
            exist_ok=True,
        )

        resolved_filename = _resolve_filename(
            filename,
            per_process,
        )

        file_handler = logging.handlers.TimedRotatingFileHandler(
            directory / resolved_filename,
            when="midnight",
            backupCount=backup_days,
            encoding="utf-8",
            utc=True,
            delay=True,
        )

        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)

        handlers.append(file_handler)

    if not handlers:
        raise ValueError(f"Unsupported log output: {output}")

    return handlers


def setup_logging(
    *,
    level: str = "INFO",
    service: str = "ai-service",
    service_version: str = "0.1.0",
    environment: str = "development",
    process_role: str = "api",
    instance_id: str | None = None,
    output: str | None = None,
    json_logs: bool = True,
    log_dir: str | Path = "logs",
    filename: str = "app.log",
    per_process: bool = False,
    queue_size: int = 10_000,
    backup_days: int = 14,
    console: bool = False,
    access_log_level: str = "WARNING",
    known_secrets: tuple[str, ...] = (),
) -> None:
    """Настраивает безопасное структурированное логирование."""
    global _runtime

    with _runtime_lock:
        if _runtime is not None:
            return

        if queue_size <= 0:
            raise ValueError("Logging queue size must be positive")

        # Поддерживаем старый интерфейс setup_logging.
        if output is None:
            output = "both" if console else "file"

        redactor = SecretRedactor(
            known_secrets=known_secrets,
        )

        metadata_processor = ServiceMetadataProcessor(
            service=service,
            service_version=service_version,
            environment=environment,
            process_role=process_role,
            instance_id=instance_id or _instance_id(),
        )

        timestamper = structlog.processors.TimeStamper(
            fmt="iso",
            utc=True,
        )

        structlog.configure(
            processors=[
                structlog.stdlib.filter_by_level,
                structlog.contextvars.merge_contextvars,
                structlog.stdlib.add_logger_name,
                structlog.stdlib.add_log_level,
                timestamper,
                metadata_processor,
                _extract_exception_type,
                structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
            ],
            logger_factory=structlog.stdlib.LoggerFactory(),
            wrapper_class=structlog.stdlib.BoundLogger,
            cache_logger_on_first_use=False,
        )

        renderer = (
            structlog.processors.JSONRenderer(
                ensure_ascii=False,
                allow_nan=False,
            )
            if json_logs
            else structlog.dev.ConsoleRenderer(
                colors=False,
            )
        )

        processor_formatter = structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=[
                _foreign_log_processor,
                structlog.stdlib.add_logger_name,
                structlog.stdlib.add_log_level,
                timestamper,
                metadata_processor,
                _extract_exception_type,
            ],
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                redactor,
                renderer,
            ],
            keep_exc_info=False,
            keep_stack_info=False,
        )

        log_queue: queue.Queue[logging.LogRecord] = queue.Queue(
            maxsize=queue_size,
        )

        queue_handler = SafeQueueHandler(
            log_queue,
        )

        queue_handler.setFormatter(
            processor_formatter,
        )

        queue_handler.setLevel(level)

        handlers = _build_handlers(
            output=output,
            level=level,
            log_dir=log_dir,
            filename=filename,
            per_process=per_process,
            backup_days=backup_days,
        )

        runtime = LoggingRuntime(
            log_queue=log_queue,
            queue_handler=queue_handler,
            handlers=handlers,
        )

        root = logging.getLogger()

        runtime.previous_handlers = list(
            root.handlers,
        )

        runtime.previous_level = root.level

        root.handlers.clear()

        root.addHandler(
            queue_handler,
        )

        root.setLevel(level)

        logging.getLogger("grpc").setLevel(
            access_log_level,
        )

        logging.getLogger("httpx").setLevel(
            logging.WARNING,
        )

        logging.getLogger("httpcore").setLevel(
            logging.WARNING,
        )

        logging.getLogger("sqlalchemy.engine").setLevel(
            logging.WARNING,
        )

        runtime.start()

        _runtime = runtime


class _AutoLogger:
    """Предоставляет логгер с именем вызывающего модуля."""

    __slots__ = ()

    def __getattr__(
        self,
        attr: str,
    ) -> Any:
        if attr.startswith("__"):
            raise AttributeError(attr)

        name = sys._getframe(1).f_globals.get(
            "__name__",
            "__main__",
        )

        log = _loggers.get(name)

        if log is None:
            log = structlog.get_logger(name)

            _loggers[name] = log

        return getattr(log, attr)


logger = cast(
    "structlog.stdlib.BoundLogger",
    _AutoLogger(),
)


def get_logger(
    name: str | None = None,
) -> structlog.stdlib.BoundLogger:
    """Возвращает структурированный логгер указанного модуля."""
    if name is None:
        name = sys._getframe(1).f_globals.get(
            "__name__",
            "__main__",
        )

    return structlog.get_logger(name)


def dropped_logs() -> int:
    """Возвращает количество отброшенных записей текущего runtime."""
    if _runtime is None:
        return 0

    return _runtime.queue_handler.dropped


def shutdown_logging(
    timeout: float = 5.0,
) -> bool:
    """Останавливает логирование с ограниченным временем ожидания."""
    global _runtime

    with _runtime_lock:
        runtime = _runtime

        if runtime is None:
            return True

        root = logging.getLogger()

        runtime.queue_handler.stop_accepting()

        root.removeHandler(
            runtime.queue_handler,
        )

        completed = runtime.stop(
            timeout=timeout,
        )

        if not completed:
            sys.stderr.write("Logging shutdown timeout exceeded\n")

            return False

        dropped = runtime.queue_handler.dropped

        if dropped:
            sys.stderr.write(f"Log records dropped: {dropped}\n")

        runtime.queue_handler.close()

        root.handlers[:] = runtime.previous_handlers

        root.setLevel(
            runtime.previous_level,
        )

        _runtime = None

        return True


def init_logging() -> None:
    """Инициализирует логирование из настроек приложения."""
    from src.core import settings

    known_secrets = tuple(
        secret.get_secret_value()
        for secret in (
            settings.POSTGRES_PASSWORD,
            settings.REDIS_PASSWORD,
            settings.OPENROUTER_API_KEY,
            settings.LANGSMITH_API_KEY,
        )
        if secret is not None
    )

    setup_logging(
        level=settings.LOG_LEVEL.value,
        service=settings.APP_NAME,
        service_version=settings.APP_VERSION,
        environment=settings.APP_ENV.value,
        process_role=settings.APP_ROLE.value,
        instance_id=settings.APP_INSTANCE_ID,
        output=settings.LOG_OUTPUT.value,
        json_logs=settings.LOG_JSON,
        log_dir=settings.LOG_DIR,
        filename=settings.LOG_FILENAME,
        per_process=settings.LOG_PER_PROCESS,
        queue_size=settings.LOG_QUEUE_SIZE,
        backup_days=settings.LOG_BACKUP_DAYS,
        console=settings.LOG_CONSOLE,
        known_secrets=known_secrets,
    )


atexit.register(shutdown_logging)
