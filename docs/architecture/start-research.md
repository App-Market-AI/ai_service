# AI Service V2 — Durable StartResearch

## Task

D-06.

## Responsibility

StartResearch accepts a new analytical research
or returns an existing research for an idempotent
request.

The operation does not execute LangGraph, LLM
providers or Analytics Service requests.

## Idempotency Key

    (tenant_id, request_id)

The canonical payload hash is SHA-256.

Existing ownership must be checked before
comparing payload hashes.

## Admission Transaction

1. Find existing request.
2. Lock global capacity.
3. Recheck existing request.
4. Resolve effective limits.
5. Reserve tenant and global capacity.
6. Create accepted research.
7. Append run_accepted event.
8. Commit.

The transaction uses READ COMMITTED isolation.

## Atomicity

Research, initial budget, capacity counters
and the first durable event are committed
in one transaction.

A failed write rolls back the entire operation.

## Replay

An identical request returns the existing run ID
and current research status.

Replay is independent of current admission limits
and effective budget policy.

A different payload for the same key is rejected.

## Cancellation and Retry

Cancellation before commit rolls back the operation.

Commit outcome may be unknown after connection loss.

Retries must preserve the original request_id
and canonical payload.

## Security

Tenant identifiers must belong to a globally
unique tenant namespace.

Repository-level tenant and user filtering
does not replace PostgreSQL RLS.

Production API activation requires the security
requirements from L-04.

## Tests

    make test-start-research-unit

    make test-start-research-integration

    make check-start-research
