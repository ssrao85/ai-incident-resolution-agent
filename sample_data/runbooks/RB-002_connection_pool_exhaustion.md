---
doc_id: RB-002
title: Database Connection Pool Exhaustion Runbook
source_type: runbook
category: database
application: All
error_codes: UCP-29, ORA-12170, ORA-00020
related_incidents: INC-0979, INC-0978
---

# Database Connection Pool Exhaustion Runbook

> SYNTHETIC DEMONSTRATION DATA. Written for the AI Incident Resolution Agent demo.

## Scope

Use this runbook when application threads cannot obtain a database connection from the connection pool
(Oracle UCP, HikariCP, or an application server data source).

## Symptoms

- Errors such as "UCP-29: Unable to get a connection", "Connection is not available, request timed out
  after 30000ms" or "Unable to acquire JDBC Connection".
- Pool metrics show active connections equal to the maximum pool size and a growing number of waiting threads.
- Request latency increases, followed by timeouts. Secondary ORA-12170 errors can appear when the
  application keeps opening new physical connections during the storm.
- ORA-00020 "maximum number of processes exceeded" on the database if several application nodes grow their
  pools at the same time.

## Common Root Causes

1. Connection leak: code paths that do not close connections, typically in exception handling.
2. Long-running queries or locks holding connections for longer than expected.
3. Traffic spike beyond the capacity the pool was sized for.
4. Pool maximum size set lower than the number of concurrent worker threads.
5. Slow database (see RB-005) so each connection is held longer.

## Diagnosis Steps

1. Review application connection pool utilization: active, idle, waiting, and total created connections.
2. Check for connection leak warnings in application logs (abandoned connection or leak detection messages).
3. Check active database sessions grouped by machine and program:
   `select machine, program, status, count(*) from v$session group by machine, program, status`.
   Many INACTIVE sessions from one application node suggest a leak.
4. Identify long-running SQL using `v$session` and `v$sql` (elapsed time, blocking sessions).
5. Correlate the onset with recent deployments.

## Resolution Guidance

- Immediate mitigation: perform a rolling restart of affected application instances to release leaked
  connections (resolution procedure RES-002). This is temporary if a leak exists.
- Enable abandoned connection timeout or leak detection so leaked connections are reclaimed.
- Fix the code defect (for example use try-with-resources) and deploy through normal change management.
- Resize the pool only after confirming the database can accept more sessions.

## Verification

- Pool waiting threads return to zero and active connections stay below 70 percent of the maximum.
- Error rate for "Unable to get a connection" returns to baseline for at least 30 minutes.
