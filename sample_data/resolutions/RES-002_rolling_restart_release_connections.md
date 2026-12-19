---
doc_id: RES-002
title: Resolution Procedure - Rolling Restart to Release Leaked Database Connections
source_type: resolution_procedure
category: database
application: All
risk_level: Medium
error_codes: UCP-29, ORA-12170, ORA-00020
related_incidents: INC-0979
---

# Resolution Procedure RES-002: Rolling Restart to Release Leaked Database Connections

> SYNTHETIC DEMONSTRATION DATA. In this demo the procedure is only simulated after human approval.

## When to Use

The application connection pool is exhausted (active equals maximum, threads waiting) and leaked or stuck
connections must be released to restore service while a permanent fix is prepared.

## Risk

Medium. Instances are restarted one at a time behind the load balancer; capacity is reduced during the
restart. In-flight requests on the instance being restarted may fail and be retried.

## Procedure

1. Confirm approval and notify the application support channel.
2. Capture pool metrics and a thread dump from one affected instance for root cause analysis.
3. Remove one instance from the load balancer and wait for in-flight requests to drain (up to 60 seconds).
4. Restart the instance and wait for its health check to pass.
5. Return the instance to the load balancer and repeat for the next instance.
6. Confirm the abandoned connection timeout setting is enabled.

## Verification

1. Pool active connections below 70 percent of maximum on every instance and no waiting threads.
2. "Unable to get a connection" and ORA-12170 errors back to baseline for 30 minutes.
3. Database session count per application node stable.
