---
doc_id: RES-003
title: Resolution Procedure - Emergency Firewall Rule Restoration Request
source_type: resolution_procedure
category: network
application: All
risk_level: High
error_codes: ORA-12170, ETIMEDOUT
related_incidents: INC-0978, INC-0976
---

# Resolution Procedure RES-003: Emergency Firewall Rule Restoration Request

> SYNTHETIC DEMONSTRATION DATA. In this demo the procedure is only simulated after human approval.

## When to Use

Connectivity tests show traffic between two tiers is dropped (timeouts) and a recent firewall or security group
change removed or altered the required rule, for example TCP 1521 from the application subnet to the database.

## Risk

High. Firewall changes affect security posture and potentially many services. Requires approval from the
incident commander and Network Operations, and an emergency change record.

## Procedure

1. Collect evidence: source subnet, destination host and port, failing test output, and the change ID that
   altered the rule.
2. Open an emergency change request for Network Operations to restore the previous rule version.
3. Network Operations restores the rule from the last known good policy revision.
4. Do not open broader access than the previous rule (no any-any rules).

## Verification

1. `nc -vz <db-host> 1521` and `tnsping <alias>` succeed from every application node.
2. Application connection errors (ORA-12170) return to baseline.
3. Firewall logs no longer show denied traffic for the flow.
