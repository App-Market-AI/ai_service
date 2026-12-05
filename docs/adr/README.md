# AI Service V2 — Architecture Decision Records

## Architecture Revision 3.0

Текущая архитектура разделена на AI Service
и AI Worker Service согласно ADR-018.

Ранее созданные ADR сохраняются как история решений.

При конфликте с ADR-018 необходимо учитывать
явно описанные изменения границ ответственности.

Детали Sharded Capacity, Lease Storage,
Internal API, Ledger и других механизмов
оформляются отдельными revisions.

Proposed ADR не считаются автоматически Accepted.

## Purpose

ADR фиксируют архитектурные решения проекта.

Все разработчики и AI-агенты обязаны учитывать
актуальные Accepted ADR.

Proposed ADR описывают предварительные решения,
которые требуют согласования.

## Statuses

- Proposed — решение предложено.
- Accepted — решение согласовано.
- Rejected — решение отклонено.
- Superseded — решение заменено другим ADR.

## Decision Registry

| ID | Decision | Status |
|---|---|---|
| ADR-001 | PostgreSQL Research Queue | Accepted |
| ADR-002 | Service Identity | Accepted |
| ADR-003 | Identity and Contracts | Proposed |
| ADR-004 | Research Lifecycle | Accepted |
| ADR-005 | Capacity Registry | Proposed |
| ADR-006 | Fair-share Scheduler | Proposed |
| ADR-007 | Lease and Recovery | Proposed |
| ADR-008 | Atomic Transactions | Accepted |
| ADR-009 | LLM Budget | Proposed |
| ADR-010 | Unknown LLM Operations | Proposed |
| ADR-011 | Analytics Access | Accepted |
| ADR-012 | Fenced Checkpoints | Proposed |
| ADR-013 | Evidence and Reviewer | Accepted |
| ADR-014 | WatchRun | Accepted |
| ADR-015 | PostgreSQL RLS | Proposed |
| ADR-016 | Retention | Proposed |
| ADR-017 | Deployment | Accepted |
| ADR-018 | Control Plane and Execution Plane Separation | Accepted |

## Documents

- [ADR-001](ADR-001-postgres-queue.md)
- [ADR-002](ADR-002-service-identity.md)
- [ADR-003](ADR-003-identity-and-contracts.md)
- [ADR-004](ADR-004-research-lifecycle.md)
- [ADR-005](ADR-005-capacity-registry.md)
- [ADR-006](ADR-006-fair-scheduler.md)
- [ADR-007](ADR-007-lease-fence-recovery.md)
- [ADR-008](ADR-008-atomic-transactions.md)
- [ADR-009](ADR-009-llm-budget.md)
- [ADR-010](ADR-010-llm-unknown.md)
- [ADR-011](ADR-011-analytics-access.md)
- [ADR-012](ADR-012-fenced-checkpoints.md)
- [ADR-013](ADR-013-evidence-reviewer.md)
- [ADR-014](ADR-014-watch-run.md)
- [ADR-015](ADR-015-postgres-rls.md)
- [ADR-016](ADR-016-retention.md)
- [ADR-017](ADR-017-deployment.md)
- [ADR-018](ADR-018-control-execution-plane.md)

## Change Policy

Accepted ADR нельзя незаметно заменять
противоречащим архитектурным решением.

При изменении архитектуры необходимо:

1. Создать новый ADR или согласованную revision.
2. Описать причины изменения.
3. Описать последствия.
4. Определить migration plan.
5. Обновить зависимые документы.
6. Обновить тесты.
7. Обновить связанные задачи.
8. Согласовать изменение.

Superseded ADR должен ссылаться
на заменяющее архитектурное решение.

## Conflict Resolution

При конфликте между ADR, техническим заданием,
Trello, Miro и существующим кодом
необходимо явно зафиксировать расхождение.

Нельзя автоматически выбирать реализацию,
которая проще для разработчика.

## Development Rules

Перед выполнением задачи Developer обязан:

1. Прочитать scope задачи.
2. Проверить связанные ADR.
3. Проверить существующий код.
4. Определить ограничения.
5. Реализовать только согласованный scope.

Reviewer обязан проверять:

- Соответствие Accepted ADR.
- Отсутствие архитектурных нарушений.
- Корректность транзакционных границ.
- Tenant isolation.
- Отсутствие обхода budget и ownership.
- Наличие необходимых тестов.
