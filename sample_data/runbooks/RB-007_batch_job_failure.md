---
doc_id: RB-007
title: Scheduled Batch Job Failure Runbook
source_type: runbook
category: batch
application: Finance Settlement Batch
error_codes: ORA-01555, ORA-01652
related_incidents: INC-0974
---

# Scheduled Batch Job Failure Runbook

> SYNTHETIC DEMONSTRATION DATA. Written for the AI Incident Resolution Agent demo.

## Scope

Use this runbook when a scheduled job (nightly settlement, report generation, data export) fails or
does not complete within its window.

## Symptoms

- Scheduler marks the job as FAILED or the job exceeds its SLA window.
- Job log shows database errors such as ORA-01555 "snapshot too old" or ORA-01652 "unable to extend temp
  segment", or a missing input file.

## Common Root Causes

1. ORA-01555: undo retention too small for a long-running query, or the query runs longer than usual.
2. ORA-01652: temporary tablespace exhausted by a large sort or hash join.
3. Missing or late upstream input file.
4. Dependency job did not complete.
5. Credential expiry for the batch service account.

## Diagnosis Steps

1. Read the job log and identify the first error, not the last.
2. Check whether upstream dependencies and input files were available on time.
3. For ORA-01555, compare the query runtime with UNDO_RETENTION and check undo tablespace usage.
4. For ORA-01652, check temp tablespace usage during the job window.
5. Check whether the job is safe to re-run (idempotent) before restarting it.

## Resolution Guidance

- Re-run the job after fixing the cause, only if the job is idempotent or after cleanup (procedure RES-005).
- ORA-01555: increase UNDO_RETENTION or tune the query; avoid committing inside fetch loops.
- Missing input: coordinate with the upstream team, then re-run.
