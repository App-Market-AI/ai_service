import time
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import grpc
from grpc import RpcContext
from src.observability import logger


@dataclass
class UnaryUnaryInterceptor:
    """
    Интерсептор для unary-unary методов gRPC с логированием.

    Предоставляет функциональность для:
    - Логирования начала обработки запроса (with request metadata)
    - Логирования успешного завершения
    - Логирования ошибок/исключений
    - Получения метрик вызова (время выполнения, код статуса)
    """

    name: str = field(default="grpc-unary-interceptor", init=False)
    request_metadata_name: str = field(
        default="request-info",
        init=False,
    )

    def __post_init__(self) -> None:
        # Установка атрибутов для совместимости с API gRPC
        self._is_async = True

    async def _create_interceptor_context(
        self,
        invocation_context: grpc.aio.ServerInvocationContext,
    ) -> RpcContext:
        """
        Создание контекста вызова RPC.

        :param invocation_context: Контекст вызова от gRPC
        :return: Обёрнутый контекст вызова
        """
        # В gRPC Python для асинхронного сервера используются ServerInterceptor
        # Это абстрактный метод - реализация зависит от типа интерсептора
        return invocation_context

    async def intercept_unary_unary(
        self,
        request_deserializer: Callable[[bytes], object],
        serialization_method: grpc.SerializationMethod | None = None,
        continuation_filter_factory: Callable[
            [], Callable[[RpcContext, bytes], Iterator[grpc.aio.UnaryUnaryCallFuture]]
        ]
        | None = None,
    ) -> RpcContext:
        """
        Основная точка входа для unary-unary RPC.

        :param request_deserializer: Функция десериализации запроса
        :param serialization_method: Метод сериализации
        :param continuation_filter_factory: Фабрика фильтра продолжения (для стрима)
        :return: Контекст вызова (не используется напрямую в async server)
        """
        # Этот метод не используется напрямую в асинхронном сервере gRPC
        # Он предоставлен для совместимости с API interceptора

    @asynccontextmanager
    async def _intercept_call(
        self,
        request: object,
        context: RpcContext,
    ) -> Iterator[None]:
        """
        Контекстный менеджер для обработки вызова.

        Обеспечивает логирование на разных этапах вызова RPC.

        :param request: Данные запроса (уже десериализованы)
        :param context: Контекст gRPC с информацией о вызове
        :yield: Управление переходом в тело обработчика

        Этапы логирования:
        1. Начало обработки (метаданные запроса, имя метода)
        2. Успешный ответ (состояние, время выполнения)
        3. Ошибка (исключение, код статуса)
        """
        # Получаем метаданные запроса и имя метода
        initial_metadata = context.initial_metadata()

        request_id = context.invocation_metadata().get("request-id", str(id(request)))
        full_method = context.method().full_name if context.method() else "unknown"

        start_time: float | None = None

        try:
            # Начало обработки запроса
            start_time = time.time()

            await logger.ainfo(
                self.request_metadata_name,
                method=full_method,
                request_id=request_id,
                remote=context.peer(),
                tags={
                    key.decode("utf-8"): value.decode("utf-8")
                    for key, value in initial_metadata[:5]
                },
            )

            yield

        except Exception as e:
            # Обработка ошибки в обработчике RPC
            end_time = time.time()
            duration_seconds = end_time - start_time if start_time else 0

            status_code = context.code()
            status_details = context.details()

            await logger.aerror(
                f"{full_method} failed",
                request_id=request_id,
                error=str(e),
                exc_info=True,
                grpc_status=status_code.value[0]
                if hasattr(status_code, "value")
                else None,
                grpc_status_details=status_details[:200],  # Ограничиваем размер
            )
            raise

        finally:
            # Всегда логирование завершения (если нет ошибки)
            end_time = time.time()
            duration_seconds = end_time - start_time if start_time else 0

            if context.code() == grpc.StatusCode.OK:
                await logger.ainfo(
                    f"{full_method} completed",
                    request_id=request_id,
                    duration_seconds=duration_seconds,
                )


async def create_rpc_server_interceptor(
    interceptor_class: type[UnaryUnaryInterceptor],
) -> grpc.aio.ServerInterceptor:
    """
    Создание асинхронного интерсептора для сервера gRPC.

    :param interceptor_class: Класс интерсептора для создания экземпляра
    :return: Асинхронный интерсептор, совместимый с grpc.aio.ServerInterceptor
    """

    class AsyncUnaryInterceptor(grpc.aio.ServerInterceptor):
        """Асинхронный интерсептор gRPC."""

        def __init__(self, interceptor: UnaryUnaryInterceptor) -> None:
            self._interceptor = interceptor
            self.name = interceptor.name

        async def intercept_service(
            self,
            continuation: Callable[
                [grpc.RpcContext], Iterator[grpc.aio.UnaryUnaryCallFuture]
            ],
            invocation_context: grpc.RpcContext,
        ) -> Iterator[grpc.aio.UnaryUnaryCallFuture]:
            """
            Обработка запроса RPC.

            :param continuation: Продолжение для вызова метода обработчика
            :param invocation_context: Контекст вызова gRPC
            :yield: Результат продолжения (для передачи в обработчик)
            """
            full_method = (
                invocation_context.invocation().method()
                if invocation_context.invocation()
                else ""
            )

            await logger.ainfo(
                f"rpc_call_started",
                method=full_method,
                peer=invocation_context.peer(),
                details={"path": invocation_context.path()},
            )

            # Вызов продолжения для обработки запроса
            result = continuation(invocation_context)

            try:
                async for value in result:
                    yield value
            except Exception as e:
                await logger.aerror(
                    f"rpc_call_error",
                    method=full_method,
                    peer=invocation_context.peer(),
                    error=str(e),
                    grpc_code=value.code.value[0] if hasattr(value, "code") else None,
                )
                raise

            finally:
                await logger.ainfo(
                    f"rpc_call_ended",
                    method=full_method,
                    peer=invocation_context.peer(),
                    code=invocation_context.code().value[0]
                    if invocation_context.code()
                    else None,
                )

    return AsyncUnaryInterceptor(interceptor)
