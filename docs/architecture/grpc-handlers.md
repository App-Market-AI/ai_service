# AI Service V2 — gRPC Handlers

## Document Information

- Task: C-05
- Specification: 1.1
- Status: Proposed

## Responsibilities

The gRPC presentation layer:

- Reads validated RequestContext.
- Maps protobuf requests to Application DTO.
- Invokes injected Application Use Cases.
- Maps application results to protobuf.
- Streams application events.

Handlers do not execute SQL queries.

Handlers do not execute LangGraph.

Handlers do not call Analytics or LLM providers.

## Application Ports

- StartResearchUseCase.
- GetRunUseCase.
- CancelRunUseCase.
- WatchRunUseCase.

Ports use Python Protocol.

Ports are independent of protobuf and gRPC.

## Dependency Injection

Application Use Cases are injected into AIService.

Production implementations are connected
through the application lifespan.

Missing Use Cases return UNIMPLEMENTED.

Fake Use Cases exist only in tests.

## Durable Acceptance

StartResearch must not return ACCEPTED
before the durable database transaction commits.

Real admission is implemented in D-06.

## Idempotency

The handler does not apply current admission
limits before an existing idempotency key lookup.

The StartResearch Use Case owns admission policy.

## Response Mapping

Money and analytical metric values are serialized
as decimal strings.

Application datetime values must be timezone-aware.

Datetime values are converted into
google.protobuf.Timestamp using FromDatetime.

Nested protobuf Timestamp messages are populated
using CopyFrom.

Protobuf JSON representation uses UTC RFC3339.

Absent optional timestamp fields remain absent.

Date ranges are represented using ISO 8601
calendar dates.

## Errors

Application exceptions are handled by
ErrorMappingInterceptor.

Handlers do not expose internal exception messages.

## Cancellation

RPC cancellation propagates to Application Use Cases.

WatchRun closes its asynchronous generator.

WatchRun cancellation does not cancel ResearchRun.

## Implementation Stages

- StartResearch: D-06.
- GetRun: K-02.
- CancelRun: F-05.
- WatchRun: K-03.

## Tests

    make test-grpc-handlers

    make check-grpc-handlers

    make verify
