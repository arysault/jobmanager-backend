from decimal import Decimal

import pytest
from pydantic import BaseModel, Field

from app.ai import (
    FakeProvider,
    LLMConfigurationError,
    LLMOutputValidationError,
    estimate_cost_usd,
    get_llm_provider,
)
from app.core.config import Settings


class _Bounded(BaseModel):
    gt_int: int = Field(gt=4, lt=7)
    code: str = Field(min_length=60)
    tags: list[str] = Field(max_length=1)
    maybe: int | None
    labels: set[str]


async def test_fake_provider_respects_gt_lt_and_length_bounds() -> None:
    provider = FakeProvider()
    for prompt in ("a", "b", "c", "d", "e"):
        out = await provider.generate_structured(system="s", prompt=prompt, schema=_Bounded)
        assert 5 <= out.gt_int <= 6
        assert len(out.code) >= 60
        assert len(out.tags) == 1
        assert out.maybe is not None
        assert len(out.labels) >= 1


class _OpenFloats(BaseModel):
    unit: float = Field(gt=0, lt=1)
    tiny: float = Field(gt=0.25, lt=0.2500001)
    lower_only: float = Field(gt=10)
    upper_only: float = Field(lt=-5)
    closed: float = Field(ge=2, le=2)
    mixed_int: int = Field(gt=-3, lt=-1)
    int_upper: int = Field(le=-50)


async def test_fake_provider_float_exclusive_bounds_stay_inside() -> None:
    provider = FakeProvider()
    for prompt in (str(i) for i in range(30)):
        out = await provider.generate_structured(system="s", prompt=prompt, schema=_OpenFloats)
        assert 0 < out.unit < 1
        assert 0.25 < out.tiny < 0.2500001
        assert out.lower_only > 10
        assert out.upper_only < -5
        assert out.closed == 2
        assert out.mixed_int == -2
        assert out.int_upper <= -50


async def test_fake_provider_callable_and_invalid_canned_response() -> None:
    class Short(BaseModel):
        title: str = Field(max_length=5)

    provider = FakeProvider({Short: lambda prompt: {"title": prompt[:3]}})
    result = await provider.generate_structured(system="", prompt="abcdef", schema=Short)
    assert result.title == "abc"
    provider.register(Short, {"title": "toolongvalue"})
    with pytest.raises(LLMOutputValidationError):
        await provider.generate_structured(system="", prompt="x", schema=Short)


async def test_fake_provider_unsupported_bound_type_raises() -> None:
    class Weird(BaseModel):
        n: int = Field(ge=Decimal("1"))

    with pytest.raises(TypeError, match="unsupported bound"):
        await FakeProvider().generate_structured(system="", prompt="", schema=Weird)


def test_factory_unknown_provider_raises() -> None:
    settings = Settings.model_construct(llm_provider="mystery", environment="local")
    with pytest.raises(LLMConfigurationError, match="mystery"):
        get_llm_provider(settings)


def test_estimate_cost_unknown_model_is_none() -> None:
    assert estimate_cost_usd("no-such-model", 10, 10) is None


def test_estimate_cost_cache_weighting() -> None:
    assert estimate_cost_usd("claude-sonnet-5", 1_000_000, 0) == 2.0
    assert estimate_cost_usd("claude-sonnet-5", 0, 0, cache_creation_tokens=1_000_000) == 2.5
    assert estimate_cost_usd("claude-sonnet-5", 0, 0, cache_read_tokens=1_000_000) == 0.2
    assert estimate_cost_usd("claude-sonnet-5", 0, 1_000_000) == 10.0
