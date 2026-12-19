---
doc_id: RB-003
title: Payment API Timeout and Failure Runbook
source_type: runbook
category: application
application: Payment Processing
error_codes: HTTP-504, HTTP-503, HTTP-502
related_incidents: INC-0980, INC-0982
---

# Payment API Timeout and Failure Runbook

> SYNTHETIC DEMONSTRATION DATA. Written for the AI Incident Resolution Agent demo.

## Scope

Use this runbook for failures or timeouts of the Payment Processing API (payment authorization, capture,
refund endpoints), including HTTP 502, 503 and 504 responses returned by the API gateway.

## Symptoms

- API gateway returns HTTP 504 Gateway Timeout for /payments/authorize or /payments/capture.
- Increased p95 latency on payment endpoints, followed by timeouts.
- Checkout failures reported by customers; payment success rate drops below the normal 98 percent.

## Common Root Causes

1. Downstream card processor or third-party payment provider latency or outage.
2. Retry storms: aggressive client retries without backoff amplify load during a partial outage.
3. Missing or misconfigured circuit breaker, so threads wait on a slow dependency.
4. Database connectivity problems on the payment database (see RB-001 and RB-002).
5. Expired TLS certificate on an outbound integration endpoint (SSL handshake failures).

## Diagnosis Steps

1. Check the payment API error rate and latency per endpoint and per downstream dependency.
2. Check the status page and integration health endpoint of the card processor.
3. Review payment service logs for outbound call timeouts, SSL handshake errors and database errors.
4. Check thread pool saturation in the payment service.
5. Check whether a circuit breaker is open or closed and how many retries are being made per request.

## Resolution Guidance

- Third-party latency: enable or tighten the circuit breaker and fail fast with a clear error. Coordinate
  with the vendor. Consider routing to the secondary processor if a contract exists.
- Retry storm: reduce retries and add exponential backoff with jitter.
- Database issues: follow RB-001 or RB-002.
- TLS certificate expired: renew and deploy the certificate through change management.

## Escalation

Payment API failures affecting checkout are High severity by default and Critical when the payment success
rate drops below 80 percent.
