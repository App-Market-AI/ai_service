# AI Service V2 — gRPC Security

## Document Information

- Task: C-06
- Specification: 1.1
- Status: Transport tests prepared

## Trust Boundary

AI Service is an internal service.

Backend Service is responsible for authenticating
users and determining trusted tenant and user identity.

AI Service validates identity received through
the protobuf request body.

Identity validation is not service authentication.

## Identity Validation

Every public AI RPC requires a valid tenant_id
and user_id.

StartResearch requires a valid request_id.

GetRun, CancelRun and WatchRun require a valid run_id.

Invalid identity must be rejected before invoking
Application Use Cases.

## Metadata

Metadata must not replace or override
identity from the protobuf request body.

Correlation IDs do not grant access to resources.

## Transport Limits

The gRPC server enforces maximum incoming
and outgoing message sizes.

Oversized messages return RESOURCE_EXHAUSTED.

Transport-level errors may not include
application-specific trailing metadata.

## Public Errors

Public error details must not expose:

- SQL queries.
- Database credentials.
- Access tokens.
- Provider API keys.
- Stack traces.
- Raw user queries.
- Internal provider responses.

Application errors are mapped through
ErrorMappingInterceptor.

## Cancellation and Deadline

RPC cancellation propagates to the active Use Case.

Streaming cancellation closes the async generator.

Closing WatchRun must not cancel ResearchRun.

Durable transaction cancellation behavior
is verified after D-05 and D-06.

## Contract Compatibility

Existing protobuf field numbers and field types
must remain compatible.

RPC streaming signatures must remain compatible.

Optional field presence must be preserved.

Timestamp messages use google.protobuf.Timestamp.

Money and metric values use decimal strings.

## Tenant Isolation

Transport identity validation does not guarantee
database tenant isolation.

PostgreSQL RLS and ownership checks are required.

Actual tenant isolation is verified with real
database integration tests.

## Idempotency

Durable idempotency is implemented in D-06.

Duplicate request handling must be atomic.

Current admission limits must not invalidate
an existing matching idempotent request.

## MVP Authentication

JWT and mTLS are not mandatory for the
trusted internal MVP.

AI Service must not be exposed directly
to untrusted clients.

Network access restrictions are required.

## Deferred Security Tests

- D-06: durable idempotency and ownership.
- L-04: PostgreSQL RLS and connection pool reuse.
- K-02: GetRun cross-tenant and owner isolation.
- F-05: CancelRun cross-tenant and owner isolation.
- K-03: WatchRun cross-tenant and owner isolation.

C-06 is not fully complete until these
dependent security tests have passed.

## Local Quality Gate

    make test-ai-contract
    make test-grpc-security
    make test-security
    make check-stage-c

GitHub Actions are not used.

## Related Tasks

- C-01
- C-02
- C-03
- C-04
- C-05
- D-05
- D-06
- F-05
- K-02
- K-03
- L-04
