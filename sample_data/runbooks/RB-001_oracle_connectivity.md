---
doc_id: RB-001
title: Oracle Database Connectivity Troubleshooting Runbook
source_type: runbook
category: database
application: All
error_codes: ORA-12170, ORA-12541, ORA-12514, ORA-12537, TNS-12535
related_incidents: INC-0978, INC-0972, INC-0970
---

# Oracle Database Connectivity Troubleshooting Runbook

> SYNTHETIC DEMONSTRATION DATA. Written for the AI Incident Resolution Agent demo. Not vendor documentation.

## Scope

Use this runbook when an application cannot open new connections to an Oracle database, or when users see
Oracle Net (TNS) errors. It covers ORA-12170 (TNS: Connect timeout occurred), ORA-12541 (TNS: no listener),
ORA-12514 (listener does not currently know of service requested) and ORA-12537 (TNS: connection closed).

## Symptoms

- Application logs show ORA-12170 "TNS:Connect timeout occurred" or TNS-12535 "operation timed out".
- New database connections hang for the full connect timeout (often 20 to 60 seconds) before failing.
- Existing pooled connections may keep working while new connections fail.
- Error rates rise sharply after a network change, a database restart, or a traffic spike.

## Common Root Causes for ORA-12170

1. Network path blocked or degraded between the application tier and the database host on TCP port 1521
   (firewall rule change, security group change, routing change).
2. Database listener overloaded or not responding fast enough (very high connection storm, listener queue full).
3. Database host CPU or memory saturation, so the server process cannot be spawned within the timeout.
4. Application connection pool exhausted, causing application threads to open new physical connections
   repeatedly and queue up behind the listener (see RB-002).
5. Connect timeout configured too low for the network latency between sites (SQLNET.OUTBOUND_CONNECT_TIMEOUT,
   CONNECT_TIMEOUT in the connect descriptor).

## Diagnosis Steps

1. Check the database listener status on the database host with `lsnrctl status`. Confirm the listener is
   running and that the expected service name is registered. If the listener is down, follow RB-001 section
   "Listener Not Running" and resolution procedure RES-001.
2. Check active database sessions and process limits. Query `select count(*) from v$session` and compare with
   the `processes` and `sessions` parameters. Sessions near the limit indicate a connection storm or a leak.
3. Review application connection pool utilization (active, idle, waiting threads). A pool at its maximum size
   with waiting threads points to pool exhaustion (RB-002).
4. Verify network connectivity from an application server to the database host on port 1521, for example with
   `tnsping <alias>` or `nc -vz <db-host> 1521`. A timeout here, while the listener is up, points to a firewall
   or routing problem (RB-006).
5. Review recent changes: firewall or network maintenance, database patching, application deployments.
6. Review connection timeout configuration in sqlnet.ora and in the application data source.
7. Check the listener log (listener.log) for spikes of incoming connection requests or TNS-12535 entries.

## Listener Not Running

If `lsnrctl status` returns TNS-12541 "no listener", the listener process is not running. This commonly happens
after an unplanned host reboot or patching when the listener is not configured to auto-start. Start the
listener under change control using resolution procedure RES-001 and confirm service registration.

## Resolution Guidance

- Firewall or routing cause: restore the required rule for TCP 1521 between application and database subnets
  through the network team. Validate with `tnsping` from every application node.
- Listener overload: stagger application restarts, enable connection rate limiting on the listener, and
  investigate the source of the connection storm.
- Pool exhaustion: follow RB-002 and resolution procedure RES-002.
- Timeout too low: increase connect timeout only after confirming the network path is healthy; a larger timeout
  hides real failures.

## Escalation

Escalate to the Database Operations team for listener or instance issues and to Network Operations for
firewall or routing issues. Severity is High when a revenue-generating application (for example Payment
Processing) cannot connect, and Critical when all database-backed services are affected.
