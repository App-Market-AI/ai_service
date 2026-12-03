# ADR-004 — Research Lifecycle

## Status

Accepted

## Context

AI API, Scheduler, Worker и Sweeper должны одинаково
интерпретировать жизненный цикл исследования.

Необходимо разделять состояние выполнения,
тип успешного результата и причину ошибки.

## Alternatives

1. Единый enum всех возможных состояний.
2. Раздельные Status, ResultKind и ErrorCode.

## Decision

Использовать три независимых поля:

- ResearchStatus.
- ResultKind.
- ResearchErrorCode.

ResearchStatus:

- accepted.
- running.
- succeeded.
- failed.
- cancelled.

ResultKind:

- full.
- partial.
- no_data.
- out_of_scope.
- clarify.

Допустимые переходы определяются
ResearchStateMachine.

Реализация:

    src/domain/research/enums.py
    src/domain/research/state_machine.py

Документация:

    docs/architecture/research-lifecycle.md

## Invariants

1. Terminal status является необратимым.
2. SUCCEEDED требует ResultKind.
3. FAILED требует ErrorCode.
4. CANCELLED не содержит ResultKind.
5. CANCELLED не содержит ErrorCode.
6. ACCEPTED и RUNNING не содержат терминальный результат.
7. Heartbeat не является переходом статуса.
8. Attempt увеличивается только при Claim.
9. Recovery не увеличивает Attempt.
10. Повторная финализация не изменяет терминальный результат.
11. Отсутствие аналитических данных не является
    технической ошибкой.

## Consequences

Advantages:

- Однозначная интерпретация состояния.
- Разделение бизнес-результата и инфраструктурной ошибки.
- Возможность автоматической проверки переходов.

Trade-offs:

- Необходим явный mapping между Domain,
  PostgreSQL и Protobuf.
- SQL-операции должны дополнительно проверять
  ownership и текущий статус.

## Validation

- All state combinations.
- Invalid transitions.
- Terminal invariants.
- Cancellation.
- Expiration.
- Recovery lifecycle.
- Atomic status transitions.

## Related Tasks

- A-02
- D-01
- D-02
- E-03
- E-05
- F-04
- F-05
- J-06
