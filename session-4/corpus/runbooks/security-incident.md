---
title: Security Incident Runbook
type: runbook
version: 2025
date: 2025-04-02
status: current
---
# Security Incident Runbook

## Severity levels
- SEV1: customer data exposed or production down. Page the on-call security engineer immediately.
- SEV2: suspected compromise of one account or one service.
- SEV3: policy violation with no evidence of exposure.

## Escalation
Page the on-call engineer through the incident channel, then open an incident ticket within 15 minutes.

## Known error codes
### ERR-4012: credential rotation failed
The automatic rotation job could not replace a leaked key. Rotate it manually by running
`hctl keys rotate --force` and then confirm the old key shows as revoked in the audit console.

### ERR-4031: audit log gap
Audit events are missing for a time window. Check the log shipper, then re-ingest from the cold archive.

## After the incident
Write a blameless postmortem within 5 working days.
