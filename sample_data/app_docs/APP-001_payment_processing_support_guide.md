---
doc_id: APP-001
title: Payment Processing Application Support Guide
source_type: application_guide
category: application
application: Payment Processing
error_codes: ORA-12170, UCP-29, HTTP-504
related_incidents: INC-0978, INC-0979, INC-0980
---

# Payment Processing Application Support Guide

> SYNTHETIC DEMONSTRATION DATA. Describes a fictional application used in this demo.

## Overview

Payment Processing (service name `payment-svc`) authorizes, captures and refunds card payments for the
online store. It runs as 6 instances in the production environment behind the API gateway and connects to
the Oracle database PAYDB (service name PAYDB_PRD) on host paydb-prd-01, port 1521.

## Dependencies

- Oracle database PAYDB via Oracle UCP connection pool: minimum 10, maximum 50 connections per instance.
- External card processor API (outbound HTTPS).
- Kafka topic payments.events for downstream notifications.

## Key Configuration

- Connect timeout in the data source: 20 seconds (CONNECT_TIMEOUT in the connect descriptor).
- UCP abandoned connection timeout: 300 seconds (enabled after INC-0979).
- Outbound card processor timeout: 8 seconds with circuit breaker (enabled after INC-0980).

## Known Failure Modes

- ORA-12170 when the application subnet 10.20.4.0/24 cannot reach paydb-prd-01:1521, for example after a
  firewall policy change (INC-0978).
- Connection pool exhaustion caused by connection leaks in the refund module (INC-0979).
- HTTP 504 from the gateway when the card processor is slow (INC-0980).

## Ownership

- Application support: Payments Support team.
- Database: Database Operations team.
- Network: Network Operations team.
