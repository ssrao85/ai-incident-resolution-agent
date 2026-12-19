---
doc_id: RES-001
title: Resolution Procedure - Start or Restart the Oracle Listener
source_type: resolution_procedure
category: database
application: All
risk_level: Medium
error_codes: ORA-12541, TNS-12541, ORA-12170
related_incidents: INC-0972
---

# Resolution Procedure RES-001: Start or Restart the Oracle Listener

> SYNTHETIC DEMONSTRATION DATA. In this demo the procedure is only simulated after human approval.

## When to Use

The listener is not running (TNS-12541 no listener) or is hung and not accepting connections, confirmed by
`lsnrctl status` on the database host.

## Risk

Medium. Restarting a running listener briefly rejects new connections (existing sessions are not affected).
Requires approval from the Database Operations on-call engineer.

## Procedure

1. Confirm the change ticket and approval.
2. Log in to the database host as the oracle software owner.
3. Run `lsnrctl status` and capture the output for the incident record.
4. If the listener is down, run `lsnrctl start`. If it is hung, run `lsnrctl stop` followed by `lsnrctl start`.
5. Wait up to 60 seconds for service registration, or run `alter system register` in the instance.
6. Ensure the listener is configured to start automatically on host boot.

## Verification

1. `lsnrctl status` shows the listener running and the expected service names in READY state.
2. `tnsping <alias>` succeeds from at least two application servers.
3. Application error rate for ORA-12541 or ORA-12170 returns to baseline.
