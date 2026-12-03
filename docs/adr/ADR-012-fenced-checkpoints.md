# ADR-012 — Fenced LangGraph Checkpoints

## Status

Proposed

## Context

AI Research состоит из нескольких узлов LangGraph.

Worker может завершиться после выполнения узла,
но до завершения всего исследования.

Необходимо восстановить выполнение
без повторения подтверждённых платных операций.

## Alternatives

1. In-memory Checkpointer.
2. Redis Checkpointer.
3. Standard PostgreSQL Checkpointer without fencing.
4. PostgreSQL Checkpointer with ownership protection.

## Decision

Использовать persistent PostgreSQL Checkpoints
с обязательной защитой от stale Worker.

PostgreSQL Research Registry остаётся
источником истины.

Checkpoint используется только
для восстановления исполнения графа.

## Graph Versioning

Research Run сохраняет:

- graph_version.
- state_schema_version.
- model_policy_version.
- prompt_version references.

GraphState содержит:

- run_id.
- tenant_id.
- user_id.
- query.
- research_plan.
- app_ids.
- evidence_ids.
- metric references.
- findings.
- draft.
- reviewer decision.
- revision number.

GraphState не содержит:

- Database Session.
- Redis Client.
- gRPC Channel.
- OpenRouter API Key.
- Provider Credentials.
- Неограниченный набор исходных отзывов.

## Checkpoint Identity

Один node name недостаточен
для идентификации выполнения.

Необходимо учитывать:

- thread_id.
- checkpoint namespace.
- checkpoint identity.
- branch identity.
- execution iteration.
- graph version.

thread_id соответствует run_id.

Конкретная схема должна учитывать
семантику выбранного LangGraph Checkpointer.

## Fencing

Checkpoint write допускается только
при актуальной ownership исследования.

Проверка ownership и запись checkpoint
выполняются в одной защищённой транзакции.

Предварительная проверка lease перед вызовом
стандартного checkpointer не является
достаточной защитой от race condition.

## Recovery

После Claim Worker:

1. Загружает authoritative Research Run.
2. Проверяет graph compatibility.
3. Загружает последний допустимый checkpoint.
4. Проверяет durable LLM operations.
5. Переиспользует сохранённые успешные результаты.
6. Продолжает выполнение незавершённых шагов.

Checkpoint не разрешает автоматически
повторять unknown LLM operations.

## Invariants

1. Terminal Run не возобновляется.
2. Stale Worker не сохраняет checkpoint.
3. Checkpoint не изменяет authoritative status.
4. Checkpoint не содержит секретов.
5. GraphState ограничен по размеру.
6. Parallel branches не перезаписывают
   состояние друг друга неконтролируемо.
7. Несовместимые graph versions не запускаются
   без предусмотренной migration policy.

## Consequences

Advantages:

- Восстановление после падения Worker.
- Сохранение промежуточных результатов.
- Снижение повторных платных операций.

Trade-offs:

- Дополнительные PostgreSQL writes.
- Необходима совместимость graph versions.
- Возможна необходимость собственного
  fenced persistence adapter.

## Validation

- Resume after worker crash.
- Parallel branch persistence.
- Reviewer revision checkpoint.
- Stale worker checkpoint write.
- Incompatible schema.
- Missing checkpoint.
- Completed LLM operation without checkpoint.
- Unknown LLM operation with checkpoint.

## Related Tasks

- H-03
- H-08
- I-01
- I-02
- I-08
- J-01
- L-05
- M-05
