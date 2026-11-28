---
name: review
description: Independent read only review of the current uncommitted backend changes.
context: fork
agent: code-reviewer
---

Review the current uncommitted changes (`git status`, `git diff`, `git diff --staged`).
Run the quality gates, follow your review process and also apply security checks for input handling, LLM prompts, secrets and infra.
Return one report: Verdict, Blocking, Should fix, Nits, Good, each finding with file:line and a fix.
