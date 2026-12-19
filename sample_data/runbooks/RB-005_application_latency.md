---
doc_id: RB-005
title: Application Latency Investigation Runbook
source_type: runbook
category: application
application: All
error_codes: HTTP-504
related_incidents: INC-0977
---

# Application Latency Investigation Runbook

> SYNTHETIC DEMONSTRATION DATA. Written for the AI Incident Resolution Agent demo.

## Scope

Use this runbook when application response time increases (p95 or p99 latency above the service objective)
without a full outage.

## Symptoms

- p95 response time increased significantly compared with the 7-day baseline.
- Users report slow pages; some requests time out.
- Database time per request increases, or CPU on application servers is high.

## Common Root Causes

1. Database query regression: missing index after a schema migration, stale optimizer statistics, or a
   changed execution plan causing full table scans.
2. Resource saturation: CPU, memory (see RB-004) or thread pool exhaustion.
3. Slow downstream dependency (see RB-003).
4. Lock contention in the database.

## Diagnosis Steps

1. Break down latency by tier: application, database, downstream calls.
2. Identify the top SQL by elapsed time in the affected window (AWR or v$sql) and compare execution plans
   with the baseline.
3. Check for recent schema migrations or deployments.
4. Check optimizer statistics freshness on large tables.
5. Check application CPU, GC and thread pool metrics.

## Resolution Guidance

- Missing index: create the index through change management and gather statistics.
- Plan regression: restore the previous plan with a SQL plan baseline.
- Saturation: scale out or fix the hot code path.

## Verification

- p95 latency back within 20 percent of baseline for 1 hour.
