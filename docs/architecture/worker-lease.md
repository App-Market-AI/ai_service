# Worker Lease Architecture

## Purpose

Worker Lease is stored separately from
the main Research Registry.

The narrow lease table isolates frequent
heartbeat updates from research metadata.

## Tables

ai_research_runs:

- Research lifecycle.
- Attempt counter.
- Persistent fencing generation.
- Effective limits and budget.

ai_run_leases:

- Run identifier.
- Current worker identifier.
- Assigned fencing token.
- Lease expiration.
- Last heartbeat timestamp.

## Ownership Invariants

- RUNNING research has exactly one lease.
- ACCEPTED research has no lease.
- Terminal research has no lease.
- Lease fence matches research fence.
- Lease expiration does not exceed research deadline.
- Expired lease cannot authorize execution.
- Fencing generation survives lease deletion.

## Lock Order

Capacity Shard
-> Tenant Capacity
-> ResearchRun
-> Worker Lease
-> Research Artifacts

## Migration

V3-08 introduces the lease table.

Existing RUNNING leases are backfilled.

Existing expiration timestamps are preserved.

Expired leases are not extended.

Historical heartbeat timestamp is initialized
from research started_at.

Legacy worker_id and lease_until columns
remain available until V3-09.

## Deployment

V3-08 and V3-09 form one controlled cutover.

Legacy writers must remain stopped.

Independent dual-write is prohibited.

## Storage

PostgreSQL table fillfactor is 70.

Lease expiration index:

    lease_until, run_id

Heartbeat workload requires later
performance and WAL measurement.

## Validation

    make test-worker-lease-migration

    make check-worker-lease-migration

## Next Task

V3-09 — Research Repository Adaptation.
