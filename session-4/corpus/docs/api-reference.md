---
title: Helio API Reference
type: docs
version: 3.2
date: 2025-09-12
status: current
---
# Helio API Reference

## Authentication
Send your API token in the `Authorization: Bearer <token>` header. Tokens expire after 90 days.

## Sending a command
`POST /v2/robots/{id}/commands` queues a command for one robot and returns a command id.

## Rate limits
| Plan | Limit |
|------|-------|
| Starter | 60 requests per minute |
| Pro | 600 requests per minute |
| Enterprise | 6000 requests per minute |

## Error codes
| Code | HTTP | Meaning |
|------|------|---------|
| E-1007 | 429 | Rate limited. Wait for the number of seconds in the Retry-After header. |
| E-2001 | 401 | Invalid or expired token. |
| E-5003 | 504 | The robot did not answer in time. The command may still run. |
