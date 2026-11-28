---
name: llm-eval
description: Run the AI matching evals against the real Claude API and compare with the baseline (quality, tokens, latency, cost).
disable-model-invocation: true
---

1. Check that `ANTHROPIC_API_KEY` is set without printing it. If missing, stop and tell me.
2. Run `uv run pytest tests/evals -m eval -q`.
3. Report per fixture: expected range vs actual score, schema validation, tokens, latency, estimated cost, compared with `tests/evals/baseline.json`.
4. If results improved, offer to update the baseline. Do not update without my OK.
