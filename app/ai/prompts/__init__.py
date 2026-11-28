"""Versioned prompt templates (placeholder).

Planned layout: one module per task (e.g. ``extraction_v1.py``, ``analysis_v1.py``) exposing a
``VERSION`` string, a ``SYSTEM`` prompt and a builder for the user prompt. Untrusted text (job
descriptions) is always passed through ``app.ai.provider.wrap_untrusted``; the provider appends
``UNTRUSTED_INPUT_POLICY`` to every system prompt. Bump the version when a prompt changes so
cached results and eval baselines can be keyed by it.
"""
