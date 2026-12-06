# PostgreSQL Fair-share Scheduler

## Назначение

Scheduler определяет следующее исследование,
доступное для выполнения AI Worker.

PostgreSQL является источником истины.

Kafka используется для доставки сигналов о наличии
доступной работы и не определяет порядок выполнения.

## Доступность исследования

Исследование доступно, если:

- status = accepted;
- available_at <= database_now;
- deadline_at > database_now;
- cancel_requested = false;
- attempt < max_attempts.

Tenant и capacity shard должны иметь доступные
active slots.

Отключение admission не влияет на ранее принятые
исследования.

## Fair-share

Tenant выбирается по возрастанию effective virtual runtime.

При равенстве используется tenant_id.

Стоимость исследования определяется формулой:

    cost_units = max(1, ceil(max_total_tokens / 10000))

Начисление виртуального времени:

    charge = cost_units / weight

Вес tenant находится в диапазоне от 1 до 10.

Начисление производится только после успешного claim.

## Idle Credit

Каждый capacity shard хранит scheduler_vruntime.

Effective virtual runtime:

    max(
        tenant.virtual_runtime,
        shard.scheduler_vruntime - idle_credit,
        0
    )

Начальный idle_credit равен 5.

Watermark не уменьшается при появлении нового tenant
или завершении очереди существующего tenant.

Глобальная fairness между шардами является
приближённой и требует проверки под нагрузкой.

## Выбор исследования

MVP использует один базовый приоритет NORMAL.

Effective priority увеличивается каждые 30 секунд
доступного ожидания.

При равенстве используются:

- available_at;
- created_at;
- run_id.

## Транзакционная модель

SchedulerRepository выполняет предварительный выбор.

Предварительный выбор не изменяет Research Registry,
capacity counters, virtual runtime или Worker Lease.

Назначение исследования выполняется в E-03.

Порядок блокировок:

    Capacity Shard
        -> Tenant
        -> ResearchRun
        -> Worker Lease
        -> Child Artifacts

Условия доступности перепроверяются непосредственно
после получения необходимых блокировок.

## Безопасность

Scheduler использует отдельную роль ai_scheduler.

Роль имеет доступ только к необходимым полям
Research Registry и Capacity.

Доступ к пользовательским запросам, identity snapshots,
результатам исследований и LLM operations запрещён.

На этапе E-02 Scheduler является read-only.

## Проверки

    make test-scheduler

    make check-scheduler
