---
name: endpoint
description: Create a backend resource or endpoint end to end (model, migration, schemas, repository, service, router, tests, review).
argument-hint: "<resource or endpoint description>"
---

Create in the API: $ARGUMENTS

1. Delegate to `api-dev`: model + migration (if needed), schemas, repository, service, router, tests, and regenerate `openapi.json`.
2. Delegate to `test-engineer` for missing edge cases.
3. Delegate to `code-reviewer`. Send blocking findings back to `api-dev` (max 2 loops).
4. Summarize the new routes and contract changes, suggest a Conventional Commit message. Do not commit.
