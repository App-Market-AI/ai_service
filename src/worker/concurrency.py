import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager


class ConcurrencyLimiter:
    """Управляет локальными слотами выполнения исследований."""

    def __init__(
        self,
        *,
        max_concurrent: int,
    ) -> None:
        if type(max_concurrent) is not int or max_concurrent <= 0:
            raise ValueError(
                "Invalid maximum concurrency",
            )

        self._max_concurrent = max_concurrent

        self._semaphore = asyncio.BoundedSemaphore(
            max_concurrent,
        )

        self._acquired = 0

        self._lock = asyncio.Lock()

    @property
    def max_concurrent(self) -> int:
        """Возвращает максимальное количество слотов."""
        return self._max_concurrent

    @property
    def acquired(self) -> int:
        """Возвращает количество занятых слотов."""
        return self._acquired

    @property
    def available(self) -> int:
        """Возвращает количество свободных слотов."""
        return self._max_concurrent - self._acquired

    @property
    def is_full(self) -> bool:
        """Проверяет отсутствие свободных слотов."""
        return self.available == 0

    async def try_acquire(
        self,
        *,
        max_n: int,
    ) -> int:
        """Резервирует доступные слоты без ожидания их освобождения."""
        if type(max_n) is not int or max_n <= 0:
            raise ValueError(
                "Invalid requested slot count",
            )

        async with self._lock:
            count = min(
                max_n,
                self.available,
            )

            reserved = 0

            try:
                for _ in range(count):
                    await self._semaphore.acquire()

                    self._acquired += 1

                    reserved += 1

            except BaseException:
                self.release(reserved)

                raise

            return reserved

    def release(
        self,
        count: int = 1,
    ) -> None:
        """Освобождает ранее зарезервированные слоты."""
        if type(count) is not int or count < 0:
            raise ValueError(
                "Invalid released slot count",
            )

        if count > self._acquired:
            raise RuntimeError(
                "Cannot release unreserved slots",
            )

        for _ in range(count):
            self._semaphore.release()

        self._acquired -= count

    @asynccontextmanager
    async def reserve(
        self,
        *,
        max_n: int,
    ) -> AsyncIterator[int]:
        """Резервирует слоты с гарантированным освобождением."""
        reserved = await self.try_acquire(
            max_n=max_n,
        )

        try:
            yield reserved

        finally:
            self.release(reserved)

    @asynccontextmanager
    async def reserve_batch(
        self,
        *,
        max_n: int,
    ) -> AsyncIterator[BatchReservation]:
        """Резервирует слоты для пакетного назначения исследований."""
        count = await self.try_acquire(
            max_n=max_n,
        )

        reservation = BatchReservation(
            limiter=self,
            count=count,
        )

        try:
            yield reservation

        finally:
            reservation.close()


class BatchReservation:
    """Управляет зарезервированными слотами одной команды Claim."""

    def __init__(
        self,
        *,
        limiter: ConcurrencyLimiter,
        count: int,
    ) -> None:
        if type(count) is not int or count < 0:
            raise ValueError(
                "Invalid reservation count",
            )

        self._limiter = limiter

        self._remaining = count

        self._closed = False

    @property
    def remaining(self) -> int:
        """Возвращает количество нераспределённых слотов."""
        return self._remaining

    @property
    def closed(self) -> bool:
        """Проверяет завершение резервирования."""
        return self._closed

    def transfer(
        self,
    ) -> ExecutionSlot:
        """Передаёт один слот выполняемому исследованию."""
        if self._closed:
            raise RuntimeError(
                "Reservation is closed",
            )

        if self._remaining <= 0:
            raise RuntimeError(
                "No reserved slots available",
            )

        self._remaining -= 1

        return ExecutionSlot(
            limiter=self._limiter,
        )

    def close(self) -> None:
        """Освобождает все нераспределённые слоты."""
        if self._closed:
            return

        self._limiter.release(
            self._remaining,
        )

        self._remaining = 0

        self._closed = True


class ExecutionSlot:
    """Управляет локальным слотом отдельного исследования."""

    def __init__(
        self,
        *,
        limiter: ConcurrencyLimiter,
    ) -> None:
        self._limiter = limiter
        self._released = False
        self._started = False

    @property
    def released(self) -> bool:
        """Проверяет освобождение локального слота."""
        return self._released

    def release(self) -> None:
        """Идемпотентно освобождает локальный слот."""
        if self._released:
            return

        self._limiter.release()

        self._released = True

    def _mark_started(self) -> None:
        """Запрещает повторное использование слота."""
        if self._released:
            raise RuntimeError(
                "Execution slot has already been released",
            )

        if self._started:
            raise RuntimeError(
                "Execution slot has already been started",
            )

        self._started = True

    async def execute[T](
        self,
        operation: Callable[[], Awaitable[T]],
    ) -> T:
        """Выполняет операцию внутри зарезервированного слота."""
        self._mark_started()

        return await self._execute(operation)

    async def _execute[T](
        self,
        operation: Callable[[], Awaitable[T]],
    ) -> T:
        """Выполняет операцию и гарантированно освобождает слот."""
        try:
            return await operation()

        finally:
            self.release()

    def create_task[T](
        self,
        operation: Callable[[], Awaitable[T]],
        *,
        name: str | None = None,
    ) -> asyncio.Task[T]:
        """Создаёт задачу выполнения исследования."""
        self._mark_started()

        coroutine = self._execute(operation)

        try:
            task = asyncio.create_task(
                coroutine,
                name=name,
            )

        except BaseException:
            coroutine.close()

            self.release()

            raise

        task.add_done_callback(
            self._on_task_done,
        )

        return task

    def _on_task_done[T](
        self,
        task: asyncio.Task[T],
    ) -> None:
        """Освобождает слот при любом завершении задачи."""
        self.release()
