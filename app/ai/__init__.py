"""AI layer: LLM providers, embeddings and prompt templates.

Services import from here only; no service imports an LLM SDK directly.
"""

from app.ai.embeddings import EmbeddingProvider
from app.ai.provider import (
    UNTRUSTED_INPUT_POLICY,
    AnthropicProvider,
    FakeProvider,
    LLMCallError,
    LLMConfigurationError,
    LLMError,
    LLMOutputValidationError,
    LLMProvider,
    build_system_prompt,
    estimate_cost_usd,
    get_llm_provider,
    is_wrapped,
    parse_structured_output,
    to_output_json_schema,
    wrap_untrusted,
)

__all__ = [
    "UNTRUSTED_INPUT_POLICY",
    "AnthropicProvider",
    "EmbeddingProvider",
    "FakeProvider",
    "LLMCallError",
    "LLMConfigurationError",
    "LLMError",
    "LLMOutputValidationError",
    "LLMProvider",
    "build_system_prompt",
    "estimate_cost_usd",
    "get_llm_provider",
    "is_wrapped",
    "parse_structured_output",
    "to_output_json_schema",
    "wrap_untrusted",
]
