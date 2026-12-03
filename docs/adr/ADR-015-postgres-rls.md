# ADR-015 — PostgreSQL RLS and Database Roles

## Status

Proposed

## Context

AI Service хранит исследования разных организаций
в общей PostgreSQL database.

Ошибка в Repository не должна автоматически
приводить к раскрытию данных другого tenant.

## Alternatives

1. Application filtering only.
2. Database per tenant.
3. Schema per tenant.
4. Shared tables with PostgreSQL RLS.

## Decision

Использовать shared PostgreSQL tables
с tenant-aware queries и Row Level Security.

Application authorization сохраняется
даже при наличии RLS.

## Database Roles

Предлагаемые роли:

- ai_migration_role.
- ai_api_role.
- ai_worker_role.
- ai_sweeper_role.
- ai_readonly_monitoring_role.

Migration Role:

- Schema management.
- Migration execution.
- RLS policy management.

API Role:

- Tenant-scoped Research access.
- StartResearch.
- GetRun.
- CancelRun.
- WatchRun.

Worker Role:

- Controlled research execution.
- Claim.
- Heartbeat.
- Evidence persistence.
- LLM operations.
- Finalization.

Sweeper Role:

- Recovery.
- Expiration.
- Cancellation finalization.
- Controlled maintenance.

## Tenant Context

Tenant context устанавливается
внутри текущей транзакции.

Например:

    SELECT set_config(
        'app.tenant_id',
        :tenant_id,
        true
    );

Tenant context не должен сохраняться
между транзакциями connection pool.

## RLS Policy

Tenant-scoped tables защищаются RLS.

Отсутствующий tenant context должен
приводить к отказу доступа.

API Role не должна:

- Владеть таблицами.
- Использовать BYPASSRLS.
- Использовать superuser privileges.

Операции Scheduler, Worker и Sweeper,
которым необходим cross-tenant access,
должны использовать ограниченные политики
или специальные проверяемые database operations.

Окончательная схема privileges
утверждается до реализации L-04.

## Child Tables

Изоляция распространяется на:

- Research Runs.
- Research Results.
- Run Events.
- Evidence.
- Budget data.
- LLM Operations.
- Checkpoints.

Связанные записи не должны допускать
несогласованные tenant_id и run_id.

## Invariants

1. Пользовательские запросы tenant-scoped.
2. RLS включается до реальных пользовательских runs.
3. API Role не обходит RLS.
4. Tenant context не протекает между транзакциями.
5. Worker privileges минимальны.
6. Чужой run возвращает NOT_FOUND
   на пользовательской API границе.

## Consequences

Advantages:

- Дополнительный уровень tenant isolation.
- Защита от пропущенных фильтров в Repository.
- Разделение инфраструктурных полномочий.

Trade-offs:

- Более сложные миграции.
- Более сложные integration tests.
- Необходима корректная работа transaction pooling.
- RLS не заменяет доверенную service identity.

## Validation

- Cross-tenant reads.
- Cross-tenant writes.
- Missing tenant context.
- Connection reuse.
- API role privileges.
- Worker controlled access.
- Sweeper controlled access.
- Foreign child row insertion.
- Concurrent tenant transactions.

## Related Tasks

- C-02
- C-06
- D-02
- D-05
- L-04
