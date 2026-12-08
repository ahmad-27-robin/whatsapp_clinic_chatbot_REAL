"""Per-message OpenAI token usage and configurable USD cost estimates."""

import logging
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional

import config

logger = logging.getLogger(__name__)


def _nonnegative_int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if parsed >= 0 else None


def _token_usage_from_response(response) -> Optional[Dict[str, int]]:
    """Read token counts from LangChain usage metadata or OpenAI response metadata."""
    usage = getattr(response, "usage_metadata", None)
    if not isinstance(usage, dict) or not usage:
        response_metadata = getattr(response, "response_metadata", None) or {}
        if not isinstance(response_metadata, dict):
            return None
        usage = (
            response_metadata.get("token_usage")
            or response_metadata.get("usage")
            or {}
        )
    if not isinstance(usage, dict):
        return None

    input_tokens = _nonnegative_int(
        usage.get("input_tokens", usage.get("prompt_tokens"))
    )
    output_tokens = _nonnegative_int(
        usage.get("output_tokens", usage.get("completion_tokens"))
    )
    if input_tokens is None or output_tokens is None:
        return None

    input_details = usage.get("input_token_details") or usage.get("prompt_tokens_details") or {}
    cached_input_tokens = 0
    if isinstance(input_details, dict):
        cached_input_tokens = _nonnegative_int(
            input_details.get("cache_read", input_details.get("cached_tokens", 0))
        ) or 0

    return {
        "input_tokens": input_tokens,
        "cached_input_tokens": min(cached_input_tokens, input_tokens),
        "output_tokens": output_tokens,
    }


def _price_per_million(value: Any) -> Optional[Decimal]:
    if value is None or not str(value).strip():
        return None
    try:
        price = Decimal(str(value))
    except InvalidOperation:
        return None
    if not price.is_finite() or price < 0:
        return None
    return price


class OpenAIUsageTracker:
    """Aggregate all model/tool-planning calls made for one inbound message."""

    def __init__(self, model: str):
        self.model = model
        self.calls = 0
        self.calls_with_usage = 0
        self.input_tokens = 0
        self.cached_input_tokens = 0
        self.output_tokens = 0

    def add_response(self, response) -> None:
        self.calls += 1
        usage = _token_usage_from_response(response)
        if usage is None:
            return
        self.calls_with_usage += 1
        self.input_tokens += usage["input_tokens"]
        self.cached_input_tokens += usage["cached_input_tokens"]
        self.output_tokens += usage["output_tokens"]

    def report(self) -> Dict[str, Any]:
        input_rate = _price_per_million(config.OPENAI_INPUT_PRICE_PER_1M_USD)
        output_rate = _price_per_million(config.OPENAI_OUTPUT_PRICE_PER_1M_USD)
        cached_rate = _price_per_million(
            config.OPENAI_CACHED_INPUT_PRICE_PER_1M_USD
        )
        complete = self.calls > 0 and self.calls_with_usage == self.calls
        estimated_cost = None
        cost_status = "usage_incomplete" if not complete else "pricing_not_configured"

        if complete and input_rate is not None and output_rate is not None:
            cached_input_rate = cached_rate if cached_rate is not None else input_rate
            uncached_input_tokens = self.input_tokens - self.cached_input_tokens
            estimated_cost = (
                Decimal(uncached_input_tokens) * input_rate
                + Decimal(self.cached_input_tokens) * cached_input_rate
                + Decimal(self.output_tokens) * output_rate
            ) / Decimal(1_000_000)
            estimated_cost = format(estimated_cost.quantize(Decimal("0.00000001")), "f")
            cost_status = "estimated"

        return {
            "provider": "openai",
            "model": self.model,
            "llm_calls": self.calls,
            "calls_with_usage": self.calls_with_usage,
            "usage_complete": complete,
            "input_tokens": self.input_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.input_tokens + self.output_tokens,
            "estimated_cost_usd": estimated_cost,
            "cost_status": cost_status,
        }


def log_message_usage(conversation_id: str, report: Dict[str, Any]) -> None:
    """Log billing telemetry without logging patient text or phone numbers."""
    logger.info(
        "openai_message_usage conversation_id=%s model=%s llm_calls=%s "
        "input_tokens=%s cached_input_tokens=%s output_tokens=%s total_tokens=%s "
        "estimated_cost_usd=%s cost_status=%s",
        conversation_id,
        report["model"],
        report["llm_calls"],
        report["input_tokens"],
        report["cached_input_tokens"],
        report["output_tokens"],
        report["total_tokens"],
        report["estimated_cost_usd"] or "n/a",
        report["cost_status"],
    )
