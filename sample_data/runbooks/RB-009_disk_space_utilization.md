---
doc_id: RB-009
title: Disk Space Utilization Alert Runbook
source_type: runbook
category: infrastructure
application: All
error_codes: ORA-00257, ORA-19809
related_incidents: INC-0971
---

# Disk Space Utilization Alert Runbook

> SYNTHETIC DEMONSTRATION DATA. Written for the AI Incident Resolution Agent demo.

## Scope

Use this runbook for filesystem utilization alerts on application or database hosts, including Oracle
archive log destinations filling up.

## Symptoms

- Disk utilization alert above 85 percent (warning) or 95 percent (critical).
- Oracle errors ORA-00257 "archiver error" or ORA-19809 "limit exceeded for recovery files" when the archive
  destination is full; the database stops accepting changes.
- Application log writes fail with "No space left on device".

## Common Root Causes

1. Archive logs accumulating because RMAN backup and deletion jobs failed or were disabled.
2. Application logs not rotated.
3. Large temporary or export files left on the filesystem.

## Diagnosis Steps

1. Identify the full filesystem and the largest directories (`df -h`, `du -sh /path/* | sort -h`).
2. For Oracle hosts, check archive log destination usage and the last successful RMAN backup.
3. Check log rotation configuration for application logs.

## Resolution Guidance

- Archive logs: run an RMAN archive log backup followed by deletion of backed-up logs (resolution procedure
  RES-007 is not part of this demo; use the DBA team procedure). Never delete archive logs manually with rm.
- Application logs: compress and rotate; fix the logrotate configuration.
- Temporary files: remove only after confirming ownership.
