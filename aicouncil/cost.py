"""Cost estimation per brain, per call.

Prices are in USD per 1M tokens, last updated 2026-04. They WILL drift —
treat the dashboard as an estimate, not an audit. APIs sometimes return
exact `usage` in their stream; when they do we trust those counts. When
they don't, we approximate from char count (~4 chars/token).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Per 1M tokens, (input, output) USD
PRICE_TABLE: dict[str, tuple[float, float]] = {
    # OpenAI
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4-turbo": (10.00, 30.00),
    "o1-mini": (3.00, 12.00),
    "o1-preview": (15.00, 60.00),
    # Anthropic
    "claude-opus-4-7": (15.00, 75.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-haiku-4-5": (0.80, 4.00),
    # DeepSeek
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
    # Kimi (Moonshot)
    "moonshot-v1-8k": (1.65, 1.65),
    "moonshot-v1-32k": (3.30, 3.30),
    "moonshot-v1-128k": (8.25, 8.25),
    # Qwen
    "qwen-plus": (0.40, 1.20),
    "qwen-max": (1.60, 6.40),
    "qwen-turbo": (0.05, 0.20),
    # Gemini
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-pro": (1.25, 5.00),
    "gemini-1.5-flash": (0.075, 0.30),
    # Perplexity Sonar (varies; rough avg)
    "sonar": (1.00, 1.00),
    "sonar-pro": (3.00, 15.00),
    "sonar-reasoning": (1.00, 5.00),
}

DEFAULT_PRICE = (1.0, 3.0)


def lookup_price(model: str) -> tuple[float, float]:
    if not model:
        return DEFAULT_PRICE
    if model in PRICE_TABLE:
        return PRICE_TABLE[model]
    # fuzzy fallback by prefix
    for key, price in PRICE_TABLE.items():
        if model.startswith(key) or key.startswith(model):
            return price
    return DEFAULT_PRICE


def estimate_tokens(text: str) -> int:
    """Rough heuristic: 4 chars/token average for English."""
    if not text:
        return 0
    return max(1, len(text) // 4)


@dataclass
class CallCost:
    model: str
    tokens_in: int
    tokens_out: int
    cost_cents: int  # in fractional cents (e.g., 1234 = $0.1234)

    @property
    def usd(self) -> float:
        return self.cost_cents / 10000.0


def compute(model: str, prompt_text: str, completion_text: str,
            *, exact_tokens_in: int | None = None,
            exact_tokens_out: int | None = None) -> CallCost:
    pin, pout = lookup_price(model)
    ti = exact_tokens_in if exact_tokens_in is not None else estimate_tokens(prompt_text)
    to = exact_tokens_out if exact_tokens_out is not None else estimate_tokens(completion_text)
    # cost in USD
    usd = (ti / 1_000_000) * pin + (to / 1_000_000) * pout
    # store as 1/10000 of a cent for precision (4 decimal places of cents)
    cost_cents = int(round(usd * 10000))
    return CallCost(model=model, tokens_in=ti, tokens_out=to,
                    cost_cents=cost_cents)


def fmt_usd(cost_cents: int) -> str:
    usd = cost_cents / 10000.0
    if usd < 0.01:
        return f"${usd*100:.3f}¢"
    if usd < 1:
        return f"${usd:.4f}"
    return f"${usd:.2f}"
