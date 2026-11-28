---
name: feature
description: Build a backend feature end to end with planning, implementation, tests and independent review.
argument-hint: "<feature description>"
---

Build this backend feature: $ARGUMENTS

1. Delegate to `orchestrator` and ask for the plan first.
2. Show me the plan. If it has more than 3 tasks or changes the data model or API contract, wait for my OK.
3. Ask `orchestrator` to execute the approved plan (`architect`, `api-dev`, `llm-engineer`, `devops-engineer`, then `test-engineer`, `code-reviewer`, `security-reviewer`).
4. If behavior or setup changed, delegate to `docs-writer`.
5. Final summary: changes, contract impact for the web repo, test results, suggested Conventional Commit message. Do not commit.
