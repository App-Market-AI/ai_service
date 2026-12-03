# ADR-003 — Identity Format and Protobuf Contracts

## Status

Proposed

## Context

Backend Service использует числовые идентификаторы
пользователей и организаций.

AI Service содержит модели с UUID tenant identity.

Необходимо обеспечить совместимость Backend,
AI Service и Analytics Service.

## Alternatives

1. Использовать UUID для всех идентификаторов.
2. Использовать BIGINT для всех идентификаторов.
3. Использовать BIGINT для external identity
   и UUID для внутренних сущностей AI Service.
4. Использовать произвольные строковые идентификаторы.

## Decision

Предлагается использовать BIGINT для идентификаторов,
владельцем которых является Backend Service.

В PostgreSQL AI Service:

- tenant_id: BIGINT.
- user_id: BIGINT.
- request_id: UUID.
- run_id: UUID.
- evidence_id: UUID.

В protobuf идентификаторы передаются как string.

Для tenant_id и user_id допускаются только
канонические положительные десятичные значения,
входящие в диапазон signed BIGINT.

Диапазон:

    1 ... 9223372036854775807

Внутренние UUID должны иметь валидное
каноническое представление.

## Contract

Сохраняется существующий protobuf package:

    ai.v1

Сохраняется существующее имя сервиса:

    AIService

Методы:

- StartResearch.
- GetRun.
- CancelRun.
- WatchRun.

Все пользовательские RPC передают tenant_id и user_id.

StartResearch принимает:

- request_id.
- tenant_id.
- user_id.
- query.
- limits.

GetRun принимает:

- run_id.
- tenant_id.
- user_id.

CancelRun принимает:

- run_id.
- tenant_id.
- user_id.

WatchRun принимает:

- run_id.
- tenant_id.
- user_id.
- after_seq.

## Invariants

1. LLM не формирует identity.
2. Identity исследования не изменяется после создания.
3. request_id уникален в рамках tenant.
4. Analytics RequestContext соответствует identity run.
5. AI Service не генерирует идентификаторы организаций.
6. AI Service не генерирует идентификаторы пользователей.
7. Номера существующих protobuf fields не переиспользуются.
8. Несовместимые изменения требуют versioning policy.

## Open Questions

1. Является ли tenant исключительно организацией?
2. Как создаётся tenant для персонального пользователя?
3. Разрешено ли участникам организации читать
   исследования других участников?
4. Разрешено ли администраторам отменять чужие исследования?
5. Как Backend передаёт необходимые разрешения?

До согласования политики рекомендуется
owner-only доступ к пользовательским исследованиям.

Не допускается самостоятельно использовать user_id
в качестве tenant_id, поскольку это может привести
к пересечению пространств идентификаторов.

## Consequences

Advantages:

- Совместимость с Backend Service.
- Совместимость с Analytics RequestContext.
- Разделение внешних и внутренних идентификаторов.

Trade-offs:

- Необходима корректировка существующих UUID-моделей.
- Необходима безопасная миграция данных.
- Требуется согласование модели персональных tenants.

## Validation

- Valid BIGINT identity.
- Zero identity.
- Negative identity.
- BIGINT overflow.
- Invalid UUID.
- Foreign tenant access.
- Protobuf compatibility.
- Go/Python contract integration.

## Related Tasks

- C-01
- C-02
- C-03
- D-01
- D-02
- D-06
- G-01
- G-02
- L-04
