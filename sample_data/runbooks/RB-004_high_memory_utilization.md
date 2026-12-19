---
doc_id: RB-004
title: High Memory Utilization Runbook (JVM and Linux)
source_type: runbook
category: infrastructure
application: All
error_codes: OOM, java.lang.OutOfMemoryError
related_incidents: INC-0973
---

# High Memory Utilization Runbook (JVM and Linux)

> SYNTHETIC DEMONSTRATION DATA. Written for the AI Incident Resolution Agent demo.

## Scope

Use this runbook when a host, container or Java application shows sustained high memory utilization,
frequent garbage collection, or OutOfMemoryError.

## Symptoms

- Memory utilization alert above 90 percent for more than 10 minutes.
- java.lang.OutOfMemoryError: Java heap space in application logs.
- Long or back-to-back full GC pauses, leading to latency spikes and timeouts.
- Containers restarted by the orchestrator with reason OOMKilled.

## Common Root Causes

1. Memory leak in application code, for example an unbounded in-memory cache or a collection that is never
   cleared.
2. Heap size (-Xmx) too small for the workload, or container memory limit lower than heap plus overhead.
3. Sudden traffic increase or a very large request payload.
4. Native memory growth (thread stacks, direct buffers).

## Diagnosis Steps

1. Check memory utilization trend: a steady climb over hours or days suggests a leak; a sudden jump suggests
   load or a large payload.
2. Review GC logs for full GC frequency and heap after GC. Heap after GC that keeps rising indicates a leak.
3. Capture a heap histogram or heap dump from one instance (non-disruptive histogram first).
4. Check recent deployments and configuration changes to heap or container limits.

## Resolution Guidance

- Immediate mitigation: rolling restart of affected instances (resolution procedure RES-004). This restores
  service but does not fix a leak.
- Fix the leak (for example bound the cache size and add eviction) and deploy.
- Right-size heap and container limits based on measured usage.

## Verification

- Heap after GC is stable over at least two hours.
- No OOMKilled restarts and memory alert cleared.
