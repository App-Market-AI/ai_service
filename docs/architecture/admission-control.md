# AI Service V2 — Admission Control

## Task

D-07.

## Responsibility

Admission Control decides whether a new research
can be accepted into the durable PostgreSQL queue.

It does not execute research or external requests.

## Trusted Identity

Backend Service validates authentication,
organization membership and subscription access.

Tenant identifiers must belong to a globally
unique namespace.

## Tenant Eligibility

Tenant capacity contains admission_enabled.

Disabled admission prevents new research creation.

It does not cancel existing research or prevent
authorized idempotent replay.

## Validation

Admission validates:

- Query size.
- Tenant eligibility.
- Effective resource limits.
- Maximum research deadline.
- Tenant pending capacity.
- Tenant outstanding capacity.
- Global pending capacity.
- Global outstanding capacity.

## Idempotency

Existing research lookup must happen before
new admission checks.

A second lookup is required after acquiring the
global capacity lock.

## Transaction

Admission shares the StartResearch Unit of Work.

The lock order is:

    Global -> Tenant -> Run

Eligibility must be validated while holding
the tenant capacity row lock.

Capacity reservation, ResearchRun creation and
the initial event must commit atomically.

## Error Mapping

Invalid query or resource limits:

    INVALID_ARGUMENT

Disabled tenant admission:

    PERMISSION_DENIED

Exhausted queue capacity:

    RESOURCE_EXHAUSTED

Temporary database contention:

    UNAVAILABLE

## Existing Research

Disabled admission does not prevent:

- Authorized idempotent replay.
- Claim.
- Heartbeat.
- Recovery.
- Cancellation.
- Finalization.

## Security

Admission control is not an authentication or
authorization replacement.

Production gRPC activation requires PostgreSQL RLS
and trusted tenant identity.

## Tests

    make test-admission-unit

    make test-admission-migration

    make check-admission
