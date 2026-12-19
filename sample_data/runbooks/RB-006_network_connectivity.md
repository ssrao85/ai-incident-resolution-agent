---
doc_id: RB-006
title: Network Connectivity Troubleshooting Guide
source_type: infrastructure_guide
category: network
application: All
error_codes: ORA-12170, ETIMEDOUT, ECONNREFUSED
related_incidents: INC-0976, INC-0978
---

# Network Connectivity Troubleshooting Guide

> SYNTHETIC DEMONSTRATION DATA. Written for the AI Incident Resolution Agent demo.

## Scope

Use this guide when services cannot reach each other: connection timeouts, connection refused, or
intermittent packet loss between application, database, and messaging tiers.

## Symptoms

- Connection timeout errors (ETIMEDOUT, ORA-12170, "connect timed out") while the target service is healthy.
- Connection refused (ECONNREFUSED) indicates the host is reachable but nothing listens on the port.
- Failures start right after network maintenance, firewall policy deployment, or a routing change.

## Diagnosis Steps

1. Distinguish timeout from refused. A timeout usually means traffic is being dropped (firewall, routing).
   Refused means the port is closed (service down, listener down).
2. Test reachability from the source host to the destination host and port (`nc -vz host port`,
   `traceroute -T -p port host`).
3. Compare results from several source hosts and subnets. If only one subnet fails, suspect a firewall rule
   or route specific to that subnet.
4. Review the network change calendar for firewall, security group and routing changes in the last 24 hours.
5. Check firewall logs for denied traffic to the destination port.

## Resolution Guidance

- Firewall rule removed or changed: request the network team to restore the rule (resolution procedure
  RES-003 describes the change request workflow). Never modify production firewall rules without approval.
- Routing problem: roll back the most recent routing change.
- Intermittent loss: engage network operations with packet captures.

## Escalation

Network Operations owns firewall and routing changes. Provide source and destination IPs, ports, timestamps,
and test results.
