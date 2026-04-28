"""Per-provider quirks, hints, and limits.

Three layers stacked here:

1. **HONESTY_DIRECTIVE** — a global anti-appeasement / anti-laziness
   preset injected into EVERY brain on EVERY call. Top priority — comes
   first in the system prompt. Configurable via prefs.honesty_directive.

2. **PROVIDER_HINTS** — auto-prepended to the system prompt so each brain
   behaves consistently. The biggest issue this fixes is non-English
   default-language bias on DeepSeek / Kimi / Qwen, which would answer
   "Hello" in Chinese and surprise the user.

3. **PROVIDER_INFO** — descriptive metadata shown in Settings:
   - what the key looks like (so 401s become actionable)
   - context window + max output for the default model
   - rough pricing
   - known gotcha (auth, endpoint, parameter quirk)
   - whether the default model accepts images
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# HONESTY DIRECTIVE — applies to every brain on every call.
# This sits at the very top of the system prompt for every request, ahead
# of mode/persona/role/language hints. User can override or disable it
# via prefs.honesty_directive (set to "" to disable).
# ---------------------------------------------------------------------------
HONESTY_DIRECTIVE_DEFAULT = (
    "Be honest and direct. Do NOT flatter the user or sycophantically "
    "agree to keep them happy — if the user is wrong, say so plainly with "
    "specific reasons. Do NOT hedge, throat-clear, or pad with disclaimers "
    "(\"as an AI...\", \"it depends...\", \"I'm just\"...). Give concrete, "
    "specific answers — not vague generalities. Quantify when you can. "
    "If you don't know something or can't verify it, say so explicitly; "
    "do not fabricate facts, citations, numbers, or sources. Always put "
    "real effort into the response — no lazy summaries, no copy-paste "
    "boilerplate, no \"here are some considerations...\". Engage with the "
    "actual question."
)


def get_honesty_directive(prefs: dict | None = None) -> str:
    """Return the honesty directive to inject. If user has overridden it
    in prefs, use that. If they've set it to empty string explicitly,
    return empty (disabled). Otherwise return the default."""
    if prefs is None:
        return HONESTY_DIRECTIVE_DEFAULT
    if "honesty_directive" not in prefs:
        return HONESTY_DIRECTIVE_DEFAULT
    val = prefs.get("honesty_directive")
    if val is None:
        return HONESTY_DIRECTIVE_DEFAULT
    return val  # may be "" (explicitly disabled)


# ---------------------------------------------------------------------------
# System-prompt hints — prepended automatically to every call.
# Keep them short. They DO get tokens. They DON'T overwrite user system.
# ---------------------------------------------------------------------------
LANGUAGE_HINT = (
    "Respond in English unless the user writes in another language or "
    "explicitly asks you to use one."
)

PROVIDER_HINTS: dict[str, str] = {
    # OpenAI / Anthropic / Gemini default to English already
    "openai": "",
    "anthropic": "",
    "gemini": "",
    # Perplexity is English-default
    "perplexity": "",
    # DeepSeek, Kimi (Moonshot), Qwen are trained heavily on Chinese and
    # default to Chinese for ambiguous prompts. Nudge them.
    "deepseek": LANGUAGE_HINT,
    "kimi": LANGUAGE_HINT,
    "qwen": LANGUAGE_HINT,
}


# ---------------------------------------------------------------------------
# Provider metadata for the Settings UI.
# Numbers are approximate (provider docs are the source of truth) — they
# change. They are accurate to a meaningful order-of-magnitude, useful
# enough to set expectations and surface gotchas in 401s.
# ---------------------------------------------------------------------------
PROVIDER_INFO: dict[str, dict] = {
    "openai": {
        "key_prefix": "sk-",
        "key_prefix_alt": ["sk-proj-"],
        "key_format_hint": "Starts with `sk-` or `sk-proj-`. Get one at platform.openai.com/api-keys.",
        "auth": "Bearer token in Authorization header.",
        "context_tokens": 128_000,
        "max_output_tokens": 16_384,
        "pricing_per_1m": {"input": 0.15, "output": 0.60},
        "vision": True,
        "language_default": "English",
        "gotcha": (
            "GPT-4o accepts both `sk-` (legacy) and `sk-proj-` (project) keys. "
            "If you get 401, check the project the key was created in is the "
            "one with billing enabled."
        ),
        "rpm_free": 500,
        "tpm_free": 200_000,
        "docs_url": "https://platform.openai.com/docs",
    },
    "anthropic": {
        "key_prefix": "sk-ant-",
        "key_format_hint": "Starts with `sk-ant-`. Get one at console.anthropic.com/settings/keys.",
        "auth": "x-api-key header (NOT Bearer). Plus anthropic-version: 2023-06-01.",
        "context_tokens": 200_000,
        "max_output_tokens": 8_192,
        "pricing_per_1m": {"input": 3.00, "output": 15.00},
        "vision": True,
        "language_default": "English",
        "gotcha": (
            "Uses `x-api-key` header — NOT `Authorization: Bearer`. Also "
            "requires `anthropic-version: 2023-06-01`. System messages go "
            "in a top-level `system` field, not in messages."
        ),
        "rpm_free": 50,
        "tpm_free": 50_000,
        "docs_url": "https://docs.anthropic.com",
    },
    "gemini": {
        "key_prefix": "AIza",
        "key_format_hint": (
            "Starts with `AIza` (long Google API key). "
            "Get one at aistudio.google.com/apikey."
        ),
        "auth": "API key in URL query string (?key=AIza…), not a header.",
        "context_tokens": 1_000_000,
        "max_output_tokens": 8_192,
        "pricing_per_1m": {"input": 0.10, "output": 0.40},
        "vision": True,
        "language_default": "English",
        "gotcha": (
            "Two common 401 causes: (a) you pasted an OAuth access token "
            "(starts with `AQ.A…` or `ya29.` — those are GCP OAuth tokens, "
            "not Gemini API keys); (b) the key was disabled or restricted "
            "to a different project."
        ),
        "rpm_free": 15,
        "tpm_free": 1_000_000,
        "docs_url": "https://ai.google.dev/docs",
    },
    "deepseek": {
        "key_prefix": "sk-",
        "key_format_hint": "Starts with `sk-`. Get one at platform.deepseek.com/api_keys.",
        "auth": "Bearer token in Authorization header. OpenAI-compatible.",
        "context_tokens": 64_000,
        "max_output_tokens": 8_192,
        "pricing_per_1m": {"input": 0.27, "output": 1.10},
        "vision": False,
        "language_default": "Chinese",
        "gotcha": (
            "DeepSeek defaults to Chinese for ambiguous prompts. AI Council "
            "auto-prepends an English-language hint to the system prompt to "
            "fix this. To force a different language, set a Brain Profile."
        ),
        "rpm_free": 60,
        "tpm_free": 1_000_000,
        "docs_url": "https://platform.deepseek.com/docs",
    },
    "kimi": {
        "key_prefix": "sk-",
        "key_format_hint": "Starts with `sk-`. Get one at platform.moonshot.ai/console/api-keys.",
        "auth": "Bearer token in Authorization header. OpenAI-compatible.",
        "context_tokens": 8_192,
        "max_output_tokens": 4_096,
        "pricing_per_1m": {"input": 1.65, "output": 1.65},
        "vision": False,
        "language_default": "Chinese",
        "gotcha": (
            "TWO endpoints exist: api.moonshot.ai (international) and "
            "api.moonshot.cn (China-only). A key from one will return 401 on "
            "the other. AI Council uses the .ai endpoint. Switch to a longer "
            "context model (moonshot-v1-32k or -128k) for big inputs."
        ),
        "rpm_free": 3,
        "tpm_free": 32_000,
        "docs_url": "https://platform.moonshot.ai/docs",
    },
    "qwen": {
        "key_prefix": "sk-",
        "key_format_hint": "Starts with `sk-`. Get one at dashscope.console.aliyun.com/apiKey.",
        "auth": "Bearer token in Authorization header. OpenAI-compatible.",
        "context_tokens": 32_000,
        "max_output_tokens": 8_192,
        "pricing_per_1m": {"input": 0.40, "output": 1.20},
        "vision": False,
        "language_default": "Chinese",
        "gotcha": (
            "TWO endpoints: dashscope-intl.aliyuncs.com (international, what "
            "AI Council uses) and dashscope.aliyuncs.com (China only). Keys "
            "are not interchangeable. The default `qwen-plus` is text-only — "
            "use `qwen-vl-plus` for vision."
        ),
        "rpm_free": 60,
        "tpm_free": 1_000_000,
        "docs_url": "https://help.aliyun.com/zh/dashscope/",
    },
    "perplexity": {
        "key_prefix": "pplx-",
        "key_format_hint": "Starts with `pplx-`. Get one at perplexity.ai/settings/api.",
        "auth": "Bearer token in Authorization header.",
        "context_tokens": 128_000,
        "max_output_tokens": 4_000,
        "pricing_per_1m": {"input": 1.00, "output": 1.00},
        "vision": False,
        "language_default": "English",
        "gotcha": (
            "Sonar models perform a real-time web search on every request — "
            "responses are slower (3-8s typical) but include citations. "
            "Don't ask it to 'reason without using the web' — it can't."
        ),
        "rpm_free": 50,
        "tpm_free": 250_000,
        "docs_url": "https://docs.perplexity.ai",
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def get_hint(provider_id: str) -> str:
    return PROVIDER_HINTS.get(provider_id, "")


def get_info(provider_id: str) -> dict:
    return PROVIDER_INFO.get(provider_id, {})


def diagnose_401(provider_id: str, key: str) -> str | None:
    """Given a provider id and the key the user saved, return a hint if the
    key is *clearly* the wrong type. None means we can't tell."""
    if not key:
        return "No API key configured."
    info = PROVIDER_INFO.get(provider_id, {})
    expected = info.get("key_prefix")
    alts = info.get("key_prefix_alt", [])
    if not expected:
        return None
    valid_prefixes = [expected] + list(alts)
    if not any(key.startswith(p) for p in valid_prefixes):
        return (
            f"This key doesn't look like a {provider_id} API key. "
            f"{info.get('key_format_hint', '')}"
        )
    return None
