# AI Service V2 — Request Validation

## Document Information

- Task: C-03
- Specification: 1.1
- Status: Proposed

## Layer Responsibilities

Transport Layer:

- Protobuf deserialization.
- Request Context.
- Protobuf mapping.

Application Layer:

- Immutable request DTO.
- Canonical client payload.
- Payload hash.

Domain Layer:

- Research Limits.
- Effective Limits.
- Resource policy.
- Validation invariants.

## Query

Query must not be empty.

Leading and trailing whitespace is removed.

Letter case and internal whitespace are preserved.

Null characters and invalid Unicode are rejected.

The absolute query limit is 10000 characters.

## Identity

Request DTO uses ResearchIdentity from
RequestContextInterceptor.

Identity validation does not replace authentication
or persisted ownership checks.

## Limits

Missing optional fields and explicit zero values
have different semantics.

Money is represented using Decimal.

The proposed maximum money scale is nine digits.

Paid operations require an explicitly authorized
budget under the default MVP policy.

A zero deadline is invalid.

Server hard limits are enforced without silent clamping.

## Effective Limits

Effective limits are computed during first admission.

The effective policy snapshot is persisted with the Run.

Existing runs do not acquire new defaults automatically.

## Canonical Payload

Canonical payload contains:

- Payload schema version.
- Tenant ID.
- User ID.
- Normalized query.
- Client-provided limits.

Absent limits use null.

Equivalent decimal values use identical representations.

JSON keys are sorted.

Serialization uses UTF-8.

## Payload Hash

SHA-256 is computed over canonical payload bytes.

The binary digest is stored as PostgreSQL BYTEA.

The request ID is part of the idempotency key
and is not included in the payload hash.

Server defaults are not included in the hash.

## Idempotency

Existing idempotency keys are checked before
applying current admission limits.

Persisted ownership is checked before returning a Run.

Effective limits are resolved only for new runs.

## Watch Cursor

after_seq must be non-negative.

Maximum value is signed BIGINT.

A cursor greater than the latest stored event
is validated by the future WatchRun use case.

## Validation Errors

Invalid client input maps to INVALID_ARGUMENT.

Internal context violations are internal errors.

Public validation messages must not contain
query content, credentials or provider payloads.

## Tests

    make test-request-validation

    make check-request-validation

## Related Tasks

- C-01
- C-02
- C-04
- D-01
- D-06
- H-03
- K-03
