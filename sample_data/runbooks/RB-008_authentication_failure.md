---
doc_id: RB-008
title: Authentication and SSO Failure Runbook
source_type: runbook
category: security
application: Customer Portal
error_codes: HTTP-401, SAML-SIGNATURE-INVALID
related_incidents: INC-0975
---

# Authentication and SSO Failure Runbook

> SYNTHETIC DEMONSTRATION DATA. Written for the AI Incident Resolution Agent demo.

## Scope

Use this runbook when users cannot log in, receive HTTP 401 Unauthorized, or SSO (SAML/OIDC) logins fail.

## Symptoms

- Login failures for many users at the same time.
- Logs show "SAML signature validation failed", "invalid_token", or "certificate expired".
- Only one identity provider or one application affected.

## Common Root Causes

1. Expired or rotated signing certificate on the identity provider without updating service provider metadata.
2. Clock skew between servers causing token validation failures.
3. Identity provider outage.
4. Locked or expired service account credentials.

## Diagnosis Steps

1. Check the scope: all users or a subset, one app or many.
2. Review authentication service logs for the specific validation error.
3. Check signing certificate expiry dates in IdP and SP metadata.
4. Check NTP synchronization on application servers.

## Resolution Guidance

- Certificate expired: rotate the certificate and update SP metadata (resolution procedure RES-006 is not
  available in this demo knowledge base; follow the security team change process).
- Clock skew: resync NTP.
- IdP outage: follow the vendor status page and communicate to users.
