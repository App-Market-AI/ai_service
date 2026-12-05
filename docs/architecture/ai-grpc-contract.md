# AI Service V2 — gRPC Contract

## Document Information

- Task: C-01
- Specification: 1.1
- Status: Proposed

## Contract Location

contracts/shared/proto/ai/v1/ai_service.proto

## Service

Package:

    ai.v1

Service:

    AIService

Existing package and service names are preserved.

## RPC Methods

Unary-Unary:

- StartResearch
- GetRun
- CancelRun

Unary-Stream:

- WatchRun

## Identity

request_id and run_id use UUID.

tenant_id and user_id use canonical positive
decimal BIGINT identifiers represented as strings.

Tenant identity is validated by the trusted Backend
and checked against persisted run ownership.

The personal tenant mapping is defined separately.

## StartResearch

StartResearch performs durable acceptance.

ACCEPTED is returned only after successful
PostgreSQL transaction commit.

Idempotency key:

    tenant_id + request_id

Request payload conflicts are rejected.

## Limits

Optional protobuf fields preserve presence.

Money is represented as a decimal string.

Paid execution requires an explicitly authorized budget.

Deadline includes queue waiting time.

Server ceilings are enforced by AI Service.

## Run Status

- ACCEPTED
- RUNNING
- SUCCEEDED
- FAILED
- CANCELLED

Terminal status is immutable.

## Result Kind

- FULL
- PARTIAL
- NO_DATA
- OUT_OF_SCOPE
- CLARIFY

ResultKind is present only for successful runs.

Unavailable dependencies cannot be reported as NO_DATA.

## Answer

Answer includes:

- User-facing text.
- Verified citations.
- Source-backed metrics.
- Claims.
- Limitations.
- Clarification questions.
- Requested and actual periods.

Answer Reviewer validates the final result.

## Usage

Usage records:

- Input tokens.
- Output tokens.
- Confirmed cost.
- LLM calls.
- Analytics tool calls.
- Unknown reserved cost.
- Unknown reserved tokens.
- Usage version.

Unknown provider outcomes do not authorize
automatic retries or reservation release.

## GetRun

Returns the persisted research state.

Ownership validation is required.

Research execution errors are represented
inside ResearchRun.

Transport errors use gRPC Status Codes.

## CancelRun

ACCEPTED runs may be finalized immediately.

RUNNING runs receive a cancellation request.

Terminal runs return their existing status.

Deadline and cancellation races are resolved
inside a PostgreSQL transaction.

## WatchRun

WatchRun uses server-side streaming.

The cursor is after_seq.

Events are ordered by seq within a run.

Clients may reconnect using the last processed seq.

Events must not expose prompts, secrets,
internal graph state or provider response bodies.

## Compatibility

Existing field numbers and field types
must not be changed.

Removed fields must be reserved.

Existing enum numeric values must remain stable.

Breaking changes require a versioned API.

## Generation

Python bindings:

    make contracts-regenerate

Contract validation:

    make contracts-check

Go bindings are generated using the shared
contracts repository tooling.

## Testing

    make test-ai-contract

    make check-ai-contract

## Related ADR

- ADR-001
- ADR-003
- ADR-004
- ADR-009
- ADR-010
- ADR-013
- ADR-014
