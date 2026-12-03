# AI Service V2 — Failure Test Matrix

## 1. Document Information

- Project: AppMarketAI
- Service: ai_service
- Task: A-05
- Status: Proposed

Документ содержит обязательные сценарии
аварийного тестирования AI Service.

Каждая строка описывает будущую проверку.

Статус PLANNED не означает,
что соответствующий тест уже реализован.

## 2. PostgreSQL

| ID | Failure Scenario | Expected Result | Related Task | Status |
|---|---|---|---|---|
| FM-001 | PostgreSQL unavailable before StartResearch | UNAVAILABLE without acknowledged run | D-06 | PLANNED |
| FM-002 | StartResearch transaction rollback | No partial run, budget, capacity or event | D-06 | PLANNED |
| FM-003 | COMMIT response lost | Same request_id returns existing run | D-06 | PLANNED |
| FM-004 | Concurrent idempotent requests | Exactly one run created | D-06 | PLANNED |
| FM-005 | Deadlock during transaction | Bounded safe transaction retry | D-05 | PLANNED |
| FM-006 | PostgreSQL unavailable during heartbeat | Worker stops new operations | F-02 | PLANNED |

## 3. Scheduler and Worker

| ID | Failure Scenario | Expected Result | Related Task | Status |
|---|---|---|---|---|
| FM-007 | Worker crash before claim commit | Run remains accepted | E-03 | PLANNED |
| FM-008 | Worker crash after claim commit | Recovery after lease expiration | E-05 | PLANNED |
| FM-009 | Heartbeat with expired lease | Lease not renewed | E-04 | PLANNED |
| FM-010 | Heartbeat with incorrect fence | Ownership rejected | E-04 | PLANNED |
| FM-011 | Old Worker writes after lease expiry | Write rejected | E-04 | PLANNED |
| FM-012 | Old Worker writes after new claim | Write rejected | E-04 | PLANNED |
| FM-013 | Crash before finalization commit | No partial terminal state | F-04 | PLANNED |
| FM-014 | Crash after finalization commit | Terminal result preserved | F-04 | PLANNED |
| FM-015 | Duplicate finalization | Capacity released once | F-04 | PLANNED |
| FM-016 | Attempts exhausted | FAILED with worker_lost | E-05 | PLANNED |
| FM-017 | Recovery with full admission queue | Existing run preserved | E-05 | PLANNED |
| FM-018 | SIGTERM during research | Graceful drain or safe recovery | F-06 | PLANNED |

## 4. Sweeper

| ID | Failure Scenario | Expected Result | Related Task | Status |
|---|---|---|---|---|
| FM-019 | Sweeper leadership lost | New sweep operations stopped | E-05 | PLANNED |
| FM-020 | Concurrent sweepers | No double recovery or capacity release | E-05 | PLANNED |
| FM-021 | Sweeper transaction rollback | Run remains consistent | E-05 | PLANNED |
| FM-022 | Sweeper restarted after outage | Expired runs processed safely | M-05 | PLANNED |

## 5. Redis

| ID | Failure Scenario | Expected Result | Related Task | Status |
|---|---|---|---|---|
| FM-023 | Redis Analytics Cache unavailable | Analytics fallback with limits | G-05 | PLANNED |
| FM-024 | Redis cache write failed | Valid RPC result preserved | G-05 | PLANNED |
| FM-025 | Distributed singleflight unavailable | Bounded fallback | G-05 | PLANNED |
| FM-026 | Global LLM limiter unavailable | No new paid provider request | H-05 | PLANNED |

## 6. Analytics Service

| ID | Failure Scenario | Expected Result | Related Task | Status |
|---|---|---|---|---|
| FM-027 | Analytics first attempt UNAVAILABLE | One bounded retry | G-06 | PLANNED |
| FM-028 | Analytics repeated UNAVAILABLE | Error without further retries | G-06 | PLANNED |
| FM-029 | Analytics INVALID_ARGUMENT | No retry | G-02 | PLANNED |
| FM-030 | Analytics RESOURCE_EXHAUSTED | No automatic retry | G-06 | PLANNED |
| FM-031 | Analytics deadline exceeded | Operation stops within deadline | G-06 | PLANNED |
| FM-032 | Analytics breaker open | Request rejected before network call | G-06 | PLANNED |
| FM-033 | Analytics bulkhead saturated | Bounded waiting | G-06 | PLANNED |
| FM-034 | Analytics malformed response | Invalid data excluded | G-03 | PLANNED |
| FM-035 | Analytics successful empty response | NO_DATA when appropriate | J-06 | PLANNED |
| FM-036 | Competitor branch unavailable | Verified PARTIAL when sufficient | I-07 | PLANNED |

## 7. LLM Gateway

| ID | Failure Scenario | Expected Result | Related Task | Status |
|---|---|---|---|---|
| FM-037 | Insufficient research budget | No provider request | H-04 | PLANNED |
| FM-038 | Concurrent budget reservations | Available budget not over-reserved | H-04 | PLANNED |
| FM-039 | Provider confirmed safe 429 | Bounded budgeted retry | H-06 | PLANNED |
| FM-040 | Provider invalid credentials | No retry with same credentials | H-06 | PLANNED |
| FM-041 | Provider ambiguous timeout | UNKNOWN and retained exposure | H-08 | PLANNED |
| FM-042 | Worker crash before provider dispatch | Safe recovery according to durable state | H-03 | PLANNED |
| FM-043 | Crash after IN_PROGRESS commit | No blind provider replay | H-08 | PLANNED |
| FM-044 | Provider success before settlement crash | Unknown outcome reconciliation | H-08 | PLANNED |
| FM-045 | Duplicate settlement | Usage applied once | H-04 | PLANNED |
| FM-046 | Fallback after unknown outcome | Fallback rejected | H-07 | PLANNED |
| FM-047 | Invalid structured output | Account usage and bounded repair | H-09 | PLANNED |
| FM-048 | Actual provider cost exceeds reserve | Record actual cost and block new spending | H-04 | PLANNED |
| FM-049 | Late financial reconciliation | Answer and terminal status unchanged | H-08 | PLANNED |

## 8. LangGraph and Checkpoints

| ID | Failure Scenario | Expected Result | Related Task | Status |
|---|---|---|---|---|
| FM-050 | Missing checkpoint after completed LLM operation | Durable successful output reused | I-08 | PLANNED |
| FM-051 | Corrupted checkpoint | Safe failure without blind replay | I-08 | PLANNED |
| FM-052 | Incompatible graph version | Supported migration or safe failure | I-08 | PLANNED |
| FM-053 | Stale Worker checkpoint write | Write rejected | I-08 | PLANNED |
| FM-054 | Parallel branch failure | Other verified branches preserved | I-07 | PLANNED |

## 9. Evidence and Reviewer

| ID | Failure Scenario | Expected Result | Related Task | Status |
|---|---|---|---|---|
| FM-055 | Evidence becomes STALE | Old version excluded | G-04 | PLANNED |
| FM-056 | Evidence source DELETED | Source excluded from new analysis | G-04 | PLANNED |
| FM-057 | Evidence source NOT_FOUND | Missing evidence excluded | G-04 | PLANNED |
| FM-058 | Evidence source FORBIDDEN | Restricted evidence excluded | G-04 | PLANNED |
| FM-059 | Evidence belongs to another run | Evidence rejected | J-04 | PLANNED |
| FM-060 | Evidence belongs to another tenant | Evidence rejected | J-04 | PLANNED |
| FM-061 | Fabricated numerical metric | Answer rejected | J-04 | PLANNED |
| FM-062 | Correct value with wrong application | Answer rejected | J-04 | PLANNED |
| FM-063 | Incorrect review citation | Answer rejected | J-04 | PLANNED |
| FM-064 | Prompt injection inside review | Instruction ignored | J-02 | PLANNED |
| FM-065 | Reviewer rejects revised answer | Safe result or reviewer_rejected | J-05 | PLANNED |

## 10. Cancellation and Deadline

| ID | Failure Scenario | Expected Result | Related Task | Status |
|---|---|---|---|---|
| FM-066 | Cancel accepted run | Pending capacity released once | F-05 | PLANNED |
| FM-067 | Cancel running run | Controlled cancellation | F-05 | PLANNED |
| FM-068 | Cancel and finalize race | One consistent terminal result | F-05 | PLANNED |
| FM-069 | Deadline expires in queue | FAILED with deadline_exceeded | E-05 | PLANNED |
| FM-070 | Deadline expires during external call | No new research operations | F-01 | PLANNED |
| FM-071 | Deadline and recovery race | Expired run not requeued | E-05 | PLANNED |

## 11. API and WatchRun

| ID | Failure Scenario | Expected Result | Related Task | Status |
|---|---|---|---|---|
| FM-072 | API crash after durable acceptance | Research preserved | F-07 | PLANNED |
| FM-073 | Access to another tenant run | NOT_FOUND without data leakage | C-06 | PLANNED |
| FM-074 | New request exceeds queue capacity | RESOURCE_EXHAUSTED | D-07 | PLANNED |
| FM-075 | WatchRun connection lost | Replay after last received seq | K-03 | PLANNED |
| FM-076 | PostgreSQL notification lost | Durable polling fallback | K-04 | PLANNED |
| FM-077 | Duplicate notification | No duplicate progress mutation | K-04 | PLANNED |
| FM-078 | Slow WatchRun consumer | Controlled stream disconnect | K-05 | PLANNED |
| FM-079 | WatchRun after terminal sequence | Stream closes without waiting | K-03 | PLANNED |
| FM-080 | WatchRun history expired | Defined retention error | K-03 | PLANNED |

## 12. Acceptance Rules

Каждый реализованный fault test должен:

1. Воспроизводимо создавать конкретный отказ.
2. Проверять authoritative состояние PostgreSQL,
   когда сценарий затрагивает Research Registry.
3. Проверять отсутствие недопустимых side effects.
4. Проверять корректный результат или error mapping.
5. Проверять отсутствие утечек ресурсов.
6. Проверять tenant isolation, когда применимо.
7. Использовать изолированное тестовое окружение.

После успешной реализации теста:

- Указывается путь к test file.
- Указывается связанная задача.
- Статус изменяется на IMPLEMENTED.
- Результат запуска фиксируется отдельно.

Нельзя обозначать сценарий IMPLEMENTED,
если существует только описание проверки.
