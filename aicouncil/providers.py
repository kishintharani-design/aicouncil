"""Brain definitions and streaming.

Two kinds of brains:

  1. FIXED: 6 hardcoded brand slots (ChatGPT, Gemini, Perplexity, DeepSeek,
     Qwen, Kimi). User just supplies an API key.

  2. CUSTOM: up to 4 user-defined slots. Each has a label, endpoint URL,
     model id, API key, and an endpoint TYPE (openai-compatible or
     anthropic-compatible) so users can wire Claude, OpenRouter, Ollama,
     LM Studio, Together, Groq, or anything that speaks one of those two
     dialects.

Total ceiling: 10 brains in the council.

Every brain is resolved to a `BrainSpec`. The dispatcher `stream_spec`
handles the dialect.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import AsyncIterator

import httpx

MAX_CUSTOM_SLOTS = 4
MAX_TOTAL_BRAINS = 10


# ---------------------------------------------------------------------------
# Spec
# ---------------------------------------------------------------------------
@dataclass
class BrainSpec:
    """Fully resolved brain ready to be called."""
    id: str               # "openai", "custom_1", ...
    label: str            # display name
    endpoint_type: str    # "openai", "anthropic", "gemini"
    url: str              # for openai/anthropic, full chat URL; gemini ignores
    model: str
    api_key: str
    vision: bool = False  # whether this resolved brain accepts images


@dataclass
class FixedProvider:
    id: str
    label: str
    endpoint_type: str
    url: str
    default_model: str
    models: list[str]
    docs_url: str
    vision: bool = False  # whether the default model can accept image inputs
    # Optional region variants — when set, users can pick which endpoint to
    # hit. Kimi/Qwen have separate China vs International endpoints with
    # non-interchangeable keys. {"international": "https://...", "china": "..."}
    endpoints: dict[str, str] = field(default_factory=dict)
    default_region: str = ""


# ---------------------------------------------------------------------------
# Fixed registry — exactly the 6 brands the user specified
# ---------------------------------------------------------------------------
FIXED_PROVIDERS: dict[str, FixedProvider] = {
    "openai": FixedProvider(
        id="openai", label="ChatGPT",
        endpoint_type="openai",
        url="https://api.openai.com/v1/chat/completions",
        default_model="gpt-4o-mini",
        models=["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "o1-mini", "o1-preview"],
        docs_url="https://platform.openai.com/api-keys",
        vision=True,
    ),
    "gemini": FixedProvider(
        id="gemini", label="Gemini",
        endpoint_type="gemini",
        url="",
        default_model="gemini-2.5-flash",
        models=["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"],
        docs_url="https://aistudio.google.com/apikey",
        vision=True,
    ),
    "perplexity": FixedProvider(
        id="perplexity", label="Perplexity",
        endpoint_type="openai",
        url="https://api.perplexity.ai/chat/completions",
        default_model="sonar",
        models=["sonar", "sonar-pro", "sonar-reasoning"],
        docs_url="https://www.perplexity.ai/settings/api",
    ),
    "deepseek": FixedProvider(
        id="deepseek", label="DeepSeek",
        endpoint_type="openai",
        url="https://api.deepseek.com/v1/chat/completions",
        default_model="deepseek-chat",
        models=["deepseek-chat", "deepseek-reasoner"],
        docs_url="https://platform.deepseek.com/api_keys",
    ),
    "qwen": FixedProvider(
        id="qwen", label="Qwen",
        endpoint_type="openai",
        url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
        default_model="qwen-plus",
        models=["qwen-plus", "qwen-max", "qwen-turbo"],
        docs_url="https://dashscope.console.aliyun.com/apiKey",
        endpoints={
            "international": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
            "china": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        },
        default_region="international",
    ),
    "kimi": FixedProvider(
        id="kimi", label="Kimi",
        endpoint_type="openai",
        url="https://api.moonshot.ai/v1/chat/completions",
        default_model="moonshot-v1-8k",
        models=["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"],
        docs_url="https://platform.moonshot.ai/console/api-keys",
        endpoints={
            "international": "https://api.moonshot.ai/v1/chat/completions",
            "china": "https://api.moonshot.cn/v1/chat/completions",
        },
        default_region="international",
    ),
}


# ---------------------------------------------------------------------------
# Streamers — one per dialect
# ---------------------------------------------------------------------------
async def _stream_openai(url: str, key: str, model: str, messages: list[dict],
                         temperature: float = 0.7, timeout: float = 120.0
                         ) -> AsyncIterator[str]:
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages, "stream": True,
               "temperature": temperature}
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code != 200:
                body = await resp.aread()
                raise RuntimeError(f"HTTP {resp.status_code}: {body.decode()[:300]}")
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                    delta = obj["choices"][0].get("delta", {}).get("content")
                    if delta:
                        yield delta
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue


async def _stream_anthropic(url: str, key: str, model: str, messages: list[dict],
                            temperature: float = 0.7, timeout: float = 120.0
                            ) -> AsyncIterator[str]:
    headers = {
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }
    system_msg = next((m["content"] for m in messages if m["role"] == "system"), "")
    chat_msgs = [m for m in messages if m["role"] != "system"]
    payload = {
        "model": model, "max_tokens": 4096, "stream": True,
        "temperature": temperature, "messages": chat_msgs,
    }
    if system_msg:
        payload["system"] = system_msg
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code != 200:
                body = await resp.aread()
                raise RuntimeError(f"HTTP {resp.status_code}: {body.decode()[:300]}")
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                try:
                    obj = json.loads(data)
                    if obj.get("type") == "content_block_delta":
                        delta = obj.get("delta", {}).get("text")
                        if delta:
                            yield delta
                except json.JSONDecodeError:
                    continue


async def _stream_gemini(url_unused: str, key: str, model: str, messages: list[dict],
                         temperature: float = 0.7, timeout: float = 120.0
                         ) -> AsyncIterator[str]:
    contents = []
    system_instruction = None
    for m in messages:
        if m["role"] == "system":
            system_instruction = {"parts": [{"text": m["content"]}]}
            continue
        role = "user" if m["role"] == "user" else "model"
        content = m.get("content", "")
        # Allow callers to pre-format parts (e.g. with image inline_data).
        if isinstance(content, list):
            parts = content
        else:
            parts = [{"text": content}]
        contents.append({"role": role, "parts": parts})
    payload = {"contents": contents,
               "generationConfig": {"temperature": temperature}}
    if system_instruction:
        payload["systemInstruction"] = system_instruction
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{model}:streamGenerateContent?alt=sse&key={key}")
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", url, json=payload) as resp:
            if resp.status_code != 200:
                body = await resp.aread()
                raise RuntimeError(f"HTTP {resp.status_code}: {body.decode()[:300]}")
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                try:
                    obj = json.loads(data)
                    for cand in obj.get("candidates", []):
                        for part in cand.get("content", {}).get("parts", []):
                            txt = part.get("text")
                            if txt:
                                yield txt
                except json.JSONDecodeError:
                    continue


_STREAMERS = {
    "openai": _stream_openai,
    "anthropic": _stream_anthropic,
    "gemini": _stream_gemini,
}


async def stream_spec(spec: BrainSpec, messages: list[dict], **opts
                      ) -> AsyncIterator[str]:
    streamer = _STREAMERS.get(spec.endpoint_type)
    if streamer is None:
        raise ValueError(f"Unknown endpoint_type: {spec.endpoint_type}")
    async for chunk in streamer(spec.url, spec.api_key, spec.model, messages, **opts):
        yield chunk


# ---------------------------------------------------------------------------
# Resolution — turns a brain id + config into a callable BrainSpec
# ---------------------------------------------------------------------------
def resolve_brain(brain_id: str, keys: dict, custom_slots: list[dict],
                  model_overrides: dict | None = None,
                  region_overrides: dict | None = None) -> BrainSpec | None:
    model_overrides = model_overrides or {}
    region_overrides = region_overrides or {}
    if brain_id in FIXED_PROVIDERS:
        p = FIXED_PROVIDERS[brain_id]
        key = keys.get(brain_id)
        if not key:
            return None
        # Pick endpoint URL — user-chosen region wins, otherwise default.
        url = p.url
        if p.endpoints:
            region = region_overrides.get(brain_id) or p.default_region
            url = p.endpoints.get(region, p.url)
        return BrainSpec(
            id=p.id, label=p.label, endpoint_type=p.endpoint_type,
            url=url, model=model_overrides.get(brain_id) or p.default_model,
            api_key=key, vision=p.vision,
        )
    slot = next((s for s in custom_slots if s["id"] == brain_id), None)
    if not slot:
        return None
    if not slot.get("api_key") or not slot.get("model"):
        return None
    return BrainSpec(
        id=slot["id"], label=slot["label"] or slot["id"],
        endpoint_type=slot["endpoint_type"],
        url=slot.get("url", ""), model=slot["model"],
        api_key=slot["api_key"], vision=bool(slot.get("vision")),
    )


# ---------------------------------------------------------------------------
# Public listing
# ---------------------------------------------------------------------------
def list_fixed() -> list[dict]:
    return [
        {"id": p.id, "label": p.label, "endpoint_type": p.endpoint_type,
         "default_model": p.default_model, "models": p.models,
         "docs_url": p.docs_url, "vision": p.vision,
         "endpoints": p.endpoints,
         "default_region": p.default_region}
        for p in FIXED_PROVIDERS.values()
    ]


def list_endpoint_types() -> list[dict]:
    return [
        {"id": "openai", "label": "OpenAI-compatible (most providers)",
         "url_required": True,
         "url_hint": "e.g. https://openrouter.ai/api/v1/chat/completions"},
        {"id": "anthropic", "label": "Anthropic-compatible (Claude)",
         "url_required": True,
         "url_hint": "https://api.anthropic.com/v1/messages"},
        {"id": "gemini", "label": "Google Gemini-compatible",
         "url_required": False, "url_hint": "(URL not needed)"},
    ]
