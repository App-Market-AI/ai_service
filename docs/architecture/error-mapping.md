# AI Service V2 — Error Mapping

## Document Information

- Task: C-04
- Specification: 1.1
- Status: Proposed

## Purpose

Provide a stable and safe mapping between
application exceptions and gRPC status codes.

## Responsibilities

Domain and Application layers raise typed exceptions.

The presentation layer maps exceptions into
public transport errors.

Internal exception messages are not exposed.

## Application Errors

Application errors represent unsuccessful
API operations.

Research execution errors are persisted inside
ResearchRun and are not transport errors.

## Error Mapping

INVALID_ARGUMENT:

- Invalid identity.
- Invalid request.
- Invalid limits.
- Invalid cursor.
- Idempotency payload conflict.

NOT_FOUND:

- Missing research.
- Expired research.
- Research belonging to another tenant.
- Research belonging to another owner.

RESOURCE_EXHAUSTED:

- Admission capacity exceeded.
- Stream capacity exceeded.

UNAVAILABLE:

- Required dependency unavailable.
- Service draining.

DEADLINE_EXCEEDED:

- Application RPC deadline exceeded.

INTERNAL:

- Unexpected internal failure.

## Metadata

x-error-code contains a stable machine error code.

x-correlation-id identifies the request when available.

retry-after contains optional retry delay in seconds.

Retry metadata does not authorize automatic retries.

## Sensitive Data

Public errors must not contain:

- SQL queries.
- Database credentials.
- API keys.
- JWT.
- Provider response bodies.
- Stack traces.
- Raw user queries.
- Other tenant identifiers.

## Cancellation

CancelledError propagates unchanged.

Existing gRPC AbortError propagates unchanged.

Cancellation of WatchRun does not cancel ResearchRun.

## Interceptor Order

1. LoggingInterceptor.
2. ErrorMappingInterceptor.
3. RequestContextInterceptor.
4. AIService handler.

Health and Reflection are not processed
by ErrorMappingInterceptor.

## Idempotency

A different payload under an existing request ID
maps to INVALID_ARGUMENT.

The machine error code is idempotency_conflict.

## Authentication

UNAUTHENTICATED and PERMISSION_DENIED are
supported by the public error contract.

JWT and mTLS are not introduced in the internal MVP.

## Tests

    make test-errors

    make check-error-mapping

    make verify

## Related Tasks

- C-01
- C-02
- C-03
- C-05
- C-06
- D-01
- D-06
