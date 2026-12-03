# ADR-002 — Service Identity and Network Boundaries

## Status

Accepted

## Context

Backend Service является внешней точкой входа
для пользовательских операций.

Необходимо определить модель доверия между Backend,
AI Service и Analytics Service.

AI Service должен получать identity пользователя,
но не дублировать управление сессиями и организациями.

## Alternatives

1. Проверка пользовательского JWT каждым микросервисом.
2. mTLS и подписанный delegated user context.
3. Доверенный внутренний сетевой периметр.

## Decision

В рамках MVP используется доверенный внутренний
сетевой периметр.

Backend Service отвечает за:

- Аутентификацию.
- Авторизацию.
- Проверку пользовательской сессии.
- Проверку членства в организации.
- Проверку разрешений пользователя.

AI Service получает tenant_id и user_id
из protobuf request.

AI Service выполняет:

- Валидацию identity.
- Проверку принадлежности исследования.
- Tenant isolation.
- Проверку переданных limits.

JWT и mTLS не входят в scope текущего MVP.

## Invariants

1. AI Service не доступен напрямую из интернета.
2. Пользовательские RPC вызываются через Backend Service.
3. Все пользовательские RPC содержат необходимый context.
4. Identity не извлекается из query.
5. Identity не определяется LLM.
6. Worker использует identity сохранённого Research Run.
7. Analytics RequestContext формируется из сохранённой identity.
8. Чужой run не раскрывается через GetRun, CancelRun и WatchRun.

## Consequences

Advantages:

- Отсутствие дублирования пользовательской авторизации.
- Упрощённая интеграция микросервисов.
- Меньшая сложность MVP.

Trade-offs:

- Переданный context не является криптографически
  подтверждённой identity.
- Компрометация доверенного сетевого периметра
  может позволить подделывать identity.
- PostgreSQL RLS не защищает от поддельного,
  но формально валидного tenant_id.

Остаточный риск должен быть принят перед production.

## Validation

- Missing identity.
- Invalid identity.
- Foreign tenant access.
- Foreign user access.
- Network exposure review.
- Tenant context propagation.

## Related Tasks

- C-02
- C-03
- C-06
- G-02
- L-03
- L-04
