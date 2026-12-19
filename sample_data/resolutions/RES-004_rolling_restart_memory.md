---
doc_id: RES-004
title: Resolution Procedure - Rolling Restart for High Memory Utilization
source_type: resolution_procedure
category: infrastructure
application: All
risk_level: Medium
error_codes: OOM, java.lang.OutOfMemoryError
related_incidents: INC-0973
---

# Resolution Procedure RES-004: Rolling Restart for High Memory Utilization

> SYNTHETIC DEMONSTRATION DATA. In this demo the procedure is only simulated after human approval.

## When to Use

Application instances are close to memory exhaustion or repeatedly running full garbage collection, and service
must be restored before a permanent fix (for example a leak fix) is deployed.

## Risk

Medium. Restarting instances one at a time reduces capacity temporarily. This is mitigation only and does not
fix a memory leak; the incident may reoccur (see INC-0973 which was reopened).

## Procedure

1. Capture a heap histogram from one affected instance before restarting.
2. Drain and restart instances one at a time, waiting for health checks.
3. Monitor memory utilization after each restart.

## Verification

1. Memory utilization below 70 percent after restart.
2. No OutOfMemoryError in logs for 1 hour.
3. Create a follow-up problem ticket for the permanent fix.
