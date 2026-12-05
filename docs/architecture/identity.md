# AI Service V2 — Request Identity

## Document Information

- Task: C-02
- Specification: 1.1
- Status: Proposed

## Trust Boundary

AI Service is an internal service.

Backend Service validates:

- User authentication.
- User session.
- Organization membership.
- User permissions.
- Tenant assignment.

AI Service validates the format
of received identity identifiers.

Identity validation is not
cryptographic authentication.

## Identity

Tenant ID and User ID use canonical
positive BIGINT strings on the wire.

Allowed range:

    1 .. 9223372036854775807

Domain representation:

    int

Request ID and Run ID use canonical UUID.

Nil UUID is rejected.

## Request Context

RequestContext contains:

- ResearchIdentity.
- RPC method.
- Request ID or Run ID.

RequestContext is immutable.

## Context Isolation

Request Context uses ContextVar.

The previous context is restored after:

- Successful RPC completion.
- Application exception.
- RPC cancellation.
- Streaming handler completion.

## Interceptor Order

1. LoggingInterceptor.
2. RequestContextInterceptor.
3. AIService Handler.

## Metadata

Metadata cannot override tenant_id
or user_id from the request body.

Correlation ID is processed separately
by LoggingInterceptor.

## Ownership

Identity format validation does not
establish resource ownership.

Application Use Cases must validate
persisted tenant and user ownership.

PostgreSQL RLS is implemented in L-04.

## Trust Model Limitations

The internal MVP does not use
JWT user-context or mTLS.

A caller with access to the internal
gRPC endpoint may forge body identity.

Network isolation and trusted Backend
are mandatory assumptions.

Public access is prohibited.

## Error Semantics

Malformed identity:

    INVALID_ARGUMENT

Missing persisted resource:

    NOT_FOUND

Cross-tenant access:

    NOT_FOUND

Ownership errors are implemented
in the corresponding Use Cases.

## Tests

    make test-identity

    make test-request-context

    make check-request-context

## Related ADR

- ADR-002
- ADR-003
- ADR-015
