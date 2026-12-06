# Transactional Batch Claim

## Назначение

Transactional Claim атомарно назначает исследования
подтверждённому AI Worker.

Worker не подключается непосредственно к PostgreSQL.

## Batch

Максимальное количество исследований в одном batch — 10.

Один batch обрабатывает один capacity shard.

Batch может содержать меньше исследований,
чем запрашивает Worker.

## Порядок блокировок

    Command Receipt
        -> Capacity Shard
        -> Tenant Capacity
        -> ResearchRun
        -> Worker Lease
        -> Research Event

Заблокированные capacity shards пропускаются
через FOR UPDATE SKIP LOCKED.

## Транзакционная атомарность

В одной транзакции выполняются:

- Изменение статуса исследования.
- Увеличение attempt.
- Увеличение fencing token.
- Создание Worker Lease.
- Обновление tenant capacity.
- Обновление shard capacity.
- Начисление virtual runtime.
- Сохранение durable события.
- Сохранение command receipt.

При ошибке откатываются все изменения.

## Idempotency

Команда идентифицируется комбинацией:

    command_type
    caller_id
    command_id

Параметры команды защищены SHA-256 request hash.

Повтор команды с изменённым payload запрещён.

Повтор завершённой команды не создаёт новые назначения.

Если ранее выданная Lease потеряна,
возвращается ClaimLeaseLostError.

## Long Poll

Максимальное ожидание составляет 10 секунд.

Между попытками Claim соединение с PostgreSQL освобождается.

Промежуточный пустой результат не сохраняется
в durable receipt.

Окончательный пустой результат сохраняется.

## Lease

Lease TTL по умолчанию составляет 60 секунд.

Lease не может превышать deadline исследования.

Источником времени является PostgreSQL.

## Execution Context

Worker получает immutable snapshot:

- Research identity.
- Research query.
- Effective limits.
- Execution versions.
- Attempt.
- Fencing token.
- Worker Lease.
- Research deadline.

## Security

Claim выполняется отдельной ограниченной ролью ai_claim.

Доступ Worker к PostgreSQL запрещён.

Claim Pool не использует административные credentials.

До production activation необходимо завершить
ограничение чтения чувствительного Execution Context,
аудит ACL и интеграцию внутреннего gRPC API.

## Quality Gate

    make test-claim
    make check-claim
    make verify
