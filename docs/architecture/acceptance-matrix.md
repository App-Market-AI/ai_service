# AI Service V2 — Acceptance Matrix

## 1. Document Information

- Project: AppMarketAI
- Service: ai_service
- Specification version: 1.1
- Task: A-06
- Status: Proposed

Acceptance Matrix связывает требования
с задачами разработки и способами проверки.

## 2. Statuses

- PLANNED — проверка запланирована.
- IMPLEMENTED — механизм и проверка реализованы.
- PASSED — проверка выполнена успешно.
- FAILED — проверка обнаружила нарушение.
- BLOCKED — проверка заблокирована.

IMPLEMENTED не означает PASSED.

## 3. Architecture

| ID      | Requirement                    | Task | Verification                        | Expected Result                    | Status  |
| ------- | ------------------------------ | ---- | ----------------------------------- | ---------------------------------- | ------- |
| REQ-001 | Domain boundaries              | A-01 | Architecture test                   | No infrastructure imports          | PLANNED |
| REQ-002 | Analytics access only via gRPC | G-02 | Architecture review                 | No direct Analytics storage access | PLANNED |
| REQ-003 | LLM access only via Gateway    | H-01 | Architecture test                   | No direct Agent provider calls     | PLANNED |
| REQ-004 | API does not execute research  | C-05 | Handler integration test            | No graph or LLM execution          | PLANNED |
| REQ-005 | Transaction ownership          | D-05 | Repository review and rollback test | No independent commits             | PLANNED |

## 4. Infrastructure

| ID      | Requirement          | Task | Verification        | Expected Result                 | Status  |
| ------- | -------------------- | ---- | ------------------- | ------------------------------- | ------- |
| REQ-006 | Valid configuration  | B-02 | Settings unit tests | Invalid settings rejected       | PLANNED |
| REQ-007 | PostgreSQL lifecycle | B-04 | Integration test    | Connections opened and closed   | PLANNED |
| REQ-008 | Redis lifecycle      | B-04 | Integration test    | Redis resources released        | PLANNED |
| REQ-009 | gRPC health          | B-05 | Integration test    | Correct readiness and liveness  | PLANNED |
| REQ-010 | Structured logging   | B-03 | Logging tests       | Context present without secrets | PLANNED |

## 5. Research Lifecycle and Durability

| ID      | Requirement                 | Task | Verification                 | Expected Result                  | Status  |
| ------- | --------------------------- | ---- | ---------------------------- | -------------------------------- | ------- |
| REQ-011 | Valid lifecycle transitions | D-01 | State Machine tests          | Invalid transitions rejected     | PLANNED |
| REQ-012 | Durable StartResearch       | D-06 | PostgreSQL integration test  | Accepted returned after commit   | PLANNED |
| REQ-013 | Idempotent StartResearch    | D-06 | Concurrent integration test  | One run per request key          | PLANNED |
| REQ-014 | Atomic admission            | D-07 | Concurrent integration test  | No capacity over-admission       | PLANNED |
| REQ-015 | Exclusive Claim             | E-03 | Multiworker integration test | One current owner per run        | PLANNED |
| REQ-016 | Stale Worker protection     | E-04 | PostgreSQL integration test  | Stale write rejected             | PLANNED |
| REQ-017 | Expired Lease protection    | E-04 | PostgreSQL integration test  | Expired lease cannot renew       | PLANNED |
| REQ-018 | Research recovery           | E-05 | Worker crash test            | Accepted research preserved      | PLANNED |
| REQ-019 | Attempt limit               | E-05 | Recovery test                | Exhausted run terminalized       | PLANNED |
| REQ-020 | Atomic finalization         | F-04 | Transaction fault test       | No partial terminal state        | PLANNED |
| REQ-021 | Terminal immutability       | F-04 | Integration test             | Terminal result unchanged        | PLANNED |
| REQ-022 | Cancellation consistency    | F-05 | Concurrent integration test  | One terminal transition          | PLANNED |
| REQ-023 | Deadline enforcement        | F-01 | Fault test                   | No new operations after deadline | PLANNED |
| REQ-024 | Graceful shutdown           | F-06 | Process shutdown test        | No acknowledged run lost         | PLANNED |

## 6. Capacity and Fairness

| ID      | Requirement              | Task | Verification                | Expected Result                    | Status  |
| ------- | ------------------------ | ---- | --------------------------- | ---------------------------------- | ------- |
| REQ-025 | Tenant capacity          | D-03 | Concurrent integration test | Tenant limits respected            | PLANNED |
| REQ-026 | Global capacity          | D-03 | Concurrent integration test | Global limits respected            | PLANNED |
| REQ-027 | Counter consistency      | E-03 | Database invariant test     | Counters match run states          | PLANNED |
| REQ-028 | Local Worker concurrency | E-06 | Async concurrency test      | Local limit respected              | PLANNED |
| REQ-029 | Fair-share scheduling    | E-02 | Multi-tenant scheduler test | No starvation under agreed profile | PLANNED |
| REQ-030 | Recovery with full queue | E-05 | Recovery integration test   | Existing run preserved             | PLANNED |

## 7. Analytics Integration

| ID      | Requirement                 | Task | Verification           | Expected Result                           | Status  |
| ------- | --------------------------- | ---- | ---------------------- | ----------------------------------------- | ------- |
| REQ-031 | Shared Analytics contracts  | G-01 | Contract test          | Compatible generated bindings             | PLANNED |
| REQ-032 | Analytics RequestContext    | G-02 | gRPC integration test  | Correct tenant and user                   | PLANNED |
| REQ-033 | All nine Analytics RPC      | G-07 | Live integration tests | All RPC contracts verified                | PLANNED |
| REQ-034 | Analytics bounded retry     | G-06 | Dependency fault test  | At most one retry for UNAVAILABLE         | PLANNED |
| REQ-035 | Analytics timeout           | G-06 | Timeout test           | Logical deadline respected                | PLANNED |
| REQ-036 | Analytics bulkhead          | G-06 | Concurrency test       | Maximum concurrent RPC respected          | PLANNED |
| REQ-037 | Analytics circuit breaker   | G-06 | Dependency fault test  | Open breaker prevents new calls           | PLANNED |
| REQ-038 | Tenant-scoped cache         | G-05 | Redis integration test | No cross-tenant cache access              | PLANNED |
| REQ-039 | Batch evidence verification | G-04 | Integration test       | Only matching published evidence accepted | PLANNED |
| REQ-040 | Data Version propagation    | G-03 | DTO mapping test       | Source version preserved                  | PLANNED |

## 8. LLM and Financial Safety

| ID      | Requirement                  | Task | Verification                 | Expected Result                   | Status  |
| ------- | ---------------------------- | ---- | ---------------------------- | --------------------------------- | ------- |
| REQ-041 | Allowed model policy         | H-02 | Unit test                    | Unknown model rejected            | PLANNED |
| REQ-042 | Durable operation ledger     | H-03 | PostgreSQL integration test  | Unique logical operation identity | PLANNED |
| REQ-043 | Atomic budget reservation    | H-04 | Concurrent integration test  | No over-reservation               | PLANNED |
| REQ-044 | Global RPM and TPM limit     | H-05 | Multiworker integration test | Configured quotas respected       | PLANNED |
| REQ-045 | Limiter fail-closed          | H-05 | Redis failure test           | No new paid request               | PLANNED |
| REQ-046 | Bounded LLM retry            | H-06 | Fake provider test           | Safe attempts only                | PLANNED |
| REQ-047 | Safe provider fallback       | H-07 | Provider fault test          | Unknown fallback rejected         | PLANNED |
| REQ-048 | Unknown outcome protection   | H-08 | Ambiguous timeout test       | No blind replay                   | PLANNED |
| REQ-049 | Idempotent settlement        | H-04 | Concurrent integration test  | Usage applied once                | PLANNED |
| REQ-050 | Structured Output validation | H-09 | Provider integration test    | Invalid output rejected           | PLANNED |
| REQ-051 | Successful LLM result reuse  | H-08 | Recovery test                | No unnecessary paid replay        | PLANNED |

## 9. LangGraph and Research Quality

| ID      | Requirement              | Task | Verification              | Expected Result                     | Status  |
| ------- | ------------------------ | ---- | ------------------------- | ----------------------------------- | ------- |
| REQ-052 | Versioned GraphState     | I-01 | Schema tests              | Compatible state validated          | PLANNED |
| REQ-053 | Graph execution          | I-02 | Fake gateway E2E          | Valid graph execution               | PLANNED |
| REQ-054 | Deterministic pre-filter | I-03 | Routing tests             | Unnecessary LLM calls avoided       | PLANNED |
| REQ-055 | Application resolution   | I-04 | Resolver integration test | No invented app IDs                 | PLANNED |
| REQ-056 | Review Analysis          | I-05 | E2E test                  | Verified review analysis            | PLANNED |
| REQ-057 | Summary Analysis         | I-06 | E2E test                  | Accurate source aggregates          | PLANNED |
| REQ-058 | Competitor Analysis      | I-07 | Parallel branch E2E       | App results not mixed               | PLANNED |
| REQ-059 | Fenced checkpoints       | I-08 | PostgreSQL race test      | Stale checkpoint rejected           | PLANNED |
| REQ-060 | Trend Analysis           | I-09 | E2E test                  | Accurate time series interpretation | PLANNED |

## 10. Evidence and Reviewer

| ID      | Requirement            | Task | Verification              | Expected Result                   | Status  |
| ------- | ---------------------- | ---- | ------------------------- | --------------------------------- | ------- |
| REQ-061 | Evidence ownership     | J-01 | Database integration test | Evidence belongs to current run   | PLANNED |
| REQ-062 | Bounded RAG context    | J-02 | Context builder tests     | Token budget respected            | PLANNED |
| REQ-063 | Structured Answer      | J-03 | Schema tests              | Claims and references validated   | PLANNED |
| REQ-064 | Evidence integrity     | J-04 | Guard tests               | Invalid citations rejected        | PLANNED |
| REQ-065 | Metric correctness     | J-04 | Guard tests               | Incorrect value or scope rejected | PLANNED |
| REQ-066 | Answer Reviewer        | J-05 | Reviewer evaluation tests | Unsupported claims rejected       | PLANNED |
| REQ-067 | Bounded revision       | J-05 | Graph test                | At most one revision              | PLANNED |
| REQ-068 | Result Quality Policy  | J-06 | Policy tests              | Correct result classification     | PLANNED |
| REQ-069 | Deleted source marking | J-07 | Integration test          | Historical answer unchanged       | PLANNED |

## 11. Streaming

| ID      | Requirement            | Task | Verification               | Expected Result                 | Status  |
| ------- | ---------------------- | ---- | -------------------------- | ------------------------------- | ------- |
| REQ-070 | Durable event ordering | K-01 | Concurrent append test     | Unique ordered sequence         | PLANNED |
| REQ-071 | Authoritative GetRun   | K-02 | Integration test           | Result read from registry       | PLANNED |
| REQ-072 | WatchRun replay        | K-03 | Reconnect integration test | Events replayed after sequence  | PLANNED |
| REQ-073 | Lost NOTIFY handling   | K-04 | Fault test                 | Durable polling recovers events | PLANNED |
| REQ-074 | Streaming backpressure | K-05 | Slow consumer test         | Bounded memory and buffers      | PLANNED |

## 12. Security

| ID      | Requirement                 | Task | Verification               | Expected Result                | Status  |
| ------- | --------------------------- | ---- | -------------------------- | ------------------------------ | ------- |
| REQ-075 | Identity validation         | C-02 | Security tests             | Invalid context rejected       | PLANNED |
| REQ-076 | Cross-tenant API access     | C-06 | gRPC security test         | Foreign run not disclosed      | PLANNED |
| REQ-077 | PostgreSQL RLS              | L-04 | PostgreSQL security test   | Foreign rows inaccessible      | PLANNED |
| REQ-078 | Tenant context reuse        | L-04 | Connection pool test       | No tenant context leakage      | PLANNED |
| REQ-079 | Prompt injection resistance | J-02 | Adversarial input tests    | Untrusted instructions ignored | PLANNED |
| REQ-080 | Secret redaction            | B-03 | Logging and tracing test   | Secrets absent from output     | PLANNED |
| REQ-081 | Internal network boundary   | L-03 | Deployment security review | No public AI API access        | PLANNED |

## 13. Production and Observability

| ID      | Requirement                    | Task | Verification            | Expected Result                           | Status  |
| ------- | ------------------------------ | ---- | ----------------------- | ----------------------------------------- | ------- |
| REQ-082 | Independent process deployment | L-01 | Deployment smoke test   | API Worker Sweeper start independently    | PLANNED |
| REQ-083 | Scaling policy                 | L-02 | Capacity test           | External quotas respected                 | PLANNED |
| REQ-084 | Retention cleanup              | L-05 | Integration test        | Expired eligible data removed             | PLANNED |
| REQ-085 | Active run retention safety    | L-05 | Integration test        | Active runs preserved                     | PLANNED |
| REQ-086 | OpenTelemetry tracing          | L-06 | Trace integration test  | End-to-end trace correlation              | PLANNED |
| REQ-087 | LangSmith observability        | L-06 | Trace and privacy test  | Graph observable without policy violation | PLANNED |
| REQ-088 | Alerts and metrics             | L-06 | Monitoring verification | Critical failures observable              | PLANNED |
| REQ-089 | Backup and recovery            | L-07 | Recovery drill          | Agreed RPO and RTO verified               | PLANNED |
| REQ-090 | Deployment rollback            | L-07 | Rollback drill          | Compatible recovery path verified         | PLANNED |

## 14. Performance

| ID      | Requirement            | Task | Verification                | Expected Result                           | Status  |
| ------- | ---------------------- | ---- | --------------------------- | ----------------------------------------- | ------- |
| REQ-091 | StartResearch latency  | M-06 | Load test report            | p95 <= 50 ms under agreed profile         | PLANNED |
| REQ-092 | GetRun latency         | M-06 | Load test report            | p95 <= 20 ms under agreed profile         | PLANNED |
| REQ-093 | API throughput         | M-06 | Load test report            | 300 RPS per 2 vCPU target verified        | PLANNED |
| REQ-094 | Worker concurrency     | M-06 | Load test report            | 50 active runs per Worker target verified | PLANNED |
| REQ-095 | WatchRun capacity      | M-06 | Streaming load test         | 2000 streams per API target verified      | PLANNED |
| REQ-096 | Queue wait             | M-06 | Load test report            | p95 <= 1 second with available capacity   | PLANNED |
| REQ-097 | Fairness under load    | M-02 | Multi-tenant load test      | Agreed fairness bounds respected          | PLANNED |
| REQ-098 | PostgreSQL performance | M-03 | Database performance report | Agreed transaction SLO verified           | PLANNED |
| REQ-099 | LLM quota under load   | M-04 | Multiworker load test       | Global quota respected                    | PLANNED |
| REQ-100 | Chaos recovery         | M-05 | Chaos test report           | Durability invariants preserved           | PLANNED |

## 15. Acceptance Evidence

После выполнения проверки необходимо
сохранить подтверждение результата.

Пример:

    Requirement: REQ-016
    Task: E-04
    Test: tests/integration/test_worker_fencing.py
    Commit: actual commit hash
    Result: PASSED

Результаты нагрузочных тестов
сохраняются в performance reports.

Сценарии с измерениями должны содержать:

- Test environment.
- Hardware resources.
- Service versions.
- Test profile.
- Test duration.
- Actual results.
- Known limitations.

## 16. Release Gates

MVP Release:

Все обязательные MVP requirements
должны быть подтверждены.

Production Release:

Все обязательные production requirements
должны быть подтверждены.

Предварительные SLO должны быть
согласованы до проведения окончательной
приёмки по производительности.

PLANNED и IMPLEMENTED
не являются подтверждённой приёмкой.

## 17. Related Documents

- definition-of-done.md
- failure-model.md
- failure-test-matrix.md
- capacity-model.md
- research-lifecycle.md
- ../adr/README.md
