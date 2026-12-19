---
doc_id: RES-005
title: Resolution Procedure - Safe Re-run of a Failed Batch Job
source_type: resolution_procedure
category: batch
application: Finance Settlement Batch
risk_level: Low
error_codes: ORA-01555, ORA-01652
related_incidents: INC-0974
---

# Resolution Procedure RES-005: Safe Re-run of a Failed Batch Job

> SYNTHETIC DEMONSTRATION DATA. In this demo the procedure is only simulated after human approval.

## When to Use

A scheduled job failed, the cause has been addressed, and the job must be re-run within its business window.

## Risk

Low when the job is idempotent. Medium when partial output must be cleaned up first.

## Procedure

1. Confirm the root cause is fixed (for example UNDO_RETENTION increased or input file now available).
2. Confirm the job is idempotent or clean up partial output as documented by the job owner.
3. Re-run the job from the scheduler with the original business date parameter.
4. Monitor progress until completion.

## Verification

1. Scheduler shows the job status SUCCEEDED.
2. Output record counts match the expected totals.
3. Downstream consumers confirm receipt.
