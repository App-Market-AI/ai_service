# AI Service V2 — Research Repository and Unit of Work

## Task

D-05.

## Architecture

Application Layer depends on repository ports.

Infrastructure Layer implements repository ports
using asynchronous SQLAlchemy and PostgreSQL.

Every Unit of Work owns one AsyncSession and one
transaction.

## Transaction Ownership

Only Unit of Work manages:

- Begin.
- Commit.
- Rollback.
- Session closing.

Repositories may flush changes but must not commit
or rollback transactions.

## Explicit Commit

Changes are committed only after an explicit call
to UnitOfWork.commit().

Leaving a context without commit rolls back the
transaction.

## Lock Order

Capacity-changing lifecycle operations follow:

    Global -> Tenant -> Run

External network calls must not execute while
database locks are held.

## Research Identity

User-facing reads and locks are scoped by:

- run_id
- tenant_id
- user_id

Idempotency lookup is scoped by:

- tenant_id
- request_id

The caller must validate request ownership before
returning an existing research identifier.

## Worker Ownership

Worker operations validate:

- RUNNING status.
- Worker ID.
- Fence.
- Lease expiration.
- Research deadline.

The current PostgreSQL time must be obtained after
the parent row lock has been acquired.

Operation-specific guards must be revalidated when
necessary before writing.

## Child Artifacts

Events, results and metrics require a locked parent
research row.

Events use strictly increasing per-run sequence.

Results and metrics are insert-only.

Financial reconciliation uses a separate versioned
operation and must not rewrite Answer.

## Domain Mapping

Persisted research records are mapped into immutable
domain models.

Invalid persisted data is an internal integrity error.

## Timeouts

Statement and lock timeouts are transaction-local.

Application operations must also enforce an overall
execution deadline.

## Security

Repository filters provide application-level isolation.

PostgreSQL roles and RLS are required before exposing
the durable API.

## Tests

    make test-research-repository

    make check-research-repository
