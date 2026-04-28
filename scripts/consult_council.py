"""Meta-consultation: poll all 5 API-key brains about this product itself.

Reads keys from ~/.apex/keys.env (legacy APEX file). Writes each brain's
verdict to /tmp/aicouncil_consult/.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
import urllib.error
from pathlib import Path

OUT = Path("/tmp/aicouncil_consult")
OUT.mkdir(parents=True, exist_ok=True)

# Load keys
ENV: dict[str, str] = {}
keys_file = Path(os.path.expanduser("~/.apex/keys.env"))
if keys_file.exists():
    for line in keys_file.read_text().splitlines():
        line = line.strip().lstrip("export ").strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip('"').strip("'")


PROMPT = """\
You are being consulted as one member of a 6-AI council reviewing the design
of a new product called "AI Council" — a local web app users self-host to
run a council of up to 10 LLMs (with fixed slots for ChatGPT, Gemini,
Perplexity, DeepSeek, Qwen, Kimi, plus 4 custom slots for Claude/OpenRouter/
Ollama/etc.).

Modes already built: Ask (parallel fan-out), Vote (yes/no/uncertain), Debate
(rounds of critique), Analyze (parallel + synthesizer), Discuss (multi-turn),
Cross-examine (defender + prosecutors).

Goal: ship it as a polished sellable tool ($20-50). Competitors: Poe,
OpenRouter, ChatHub, Msty, BoltAI, TypingMind.

Give me your honest, concrete take. NO fluff. Bullet points only:

1) Top 3 features that would create real differentiation that no competitor
   has — be specific about implementation, not generic ("use AI better").

2) Top 3 unique multi-AI orchestration MODES worth building beyond
   debate/vote/cross-examine. Name them and describe the user-facing flow in
   one sentence each.

3) The single biggest technical or UX risk with this design.

4) One specific thing you (as this AI brand) would test in the product
   that would expose your blind spots vs. the others.

5) If you had to bet $10k on this product's most important feature for
   retention (users sticking around past month 1), what would it be?

Keep it tight: 200-400 words total. Concrete and specific only."""


def post(url: str, headers: dict, body: dict, timeout: int = 60) -> tuple[int | None, str]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                  headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:500]
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


def openai_compat(name: str, url: str, key: str, model: str) -> dict:
    started = time.time()
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    body = {"model": model, "messages": [{"role": "user", "content": PROMPT}],
            "temperature": 0.6, "max_tokens": 1500}
    status, raw = post(url, headers, body, timeout=120)
    out = {"brand": name, "status": status, "elapsed_s": round(time.time() - started, 2)}
    if status == 200:
        try:
            obj = json.loads(raw)
            out["text"] = obj["choices"][0]["message"]["content"]
        except Exception as e:
            out["text"] = f"PARSE_ERROR: {e}\nraw: {raw[:500]}"
    else:
        out["text"] = f"HTTP {status}: {raw}"
    return out


def gemini_call(key: str, model: str = "gemini-2.0-flash") -> dict:
    started = time.time()
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{model}:generateContent?key={key}")
    body = {"contents": [{"parts": [{"text": PROMPT}]}],
            "generationConfig": {"temperature": 0.6}}
    status, raw = post(url, {"Content-Type": "application/json"}, body, timeout=120)
    out = {"brand": "Gemini", "status": status,
           "elapsed_s": round(time.time() - started, 2)}
    if status == 200:
        try:
            obj = json.loads(raw)
            out["text"] = obj["candidates"][0]["content"]["parts"][0]["text"]
        except Exception as e:
            out["text"] = f"PARSE_ERROR: {e}\nraw: {raw[:500]}"
    else:
        out["text"] = f"HTTP {status}: {raw}"
    return out


def main() -> None:
    results = []

    if ENV.get("OPENAI_API_KEY"):
        print("→ ChatGPT")
        results.append(openai_compat(
            "ChatGPT", "https://api.openai.com/v1/chat/completions",
            ENV["OPENAI_API_KEY"], "gpt-4o-mini",
        ))

    if ENV.get("DEEPSEEK_API_KEY"):
        print("→ DeepSeek")
        results.append(openai_compat(
            "DeepSeek", "https://api.deepseek.com/v1/chat/completions",
            ENV["DEEPSEEK_API_KEY"], "deepseek-chat",
        ))

    if ENV.get("KIMI_API_KEY"):
        print("→ Kimi")
        results.append(openai_compat(
            "Kimi", "https://api.moonshot.ai/v1/chat/completions",
            ENV["KIMI_API_KEY"], "moonshot-v1-32k",
        ))

    if ENV.get("QWEN_API_KEY"):
        print("→ Qwen")
        results.append(openai_compat(
            "Qwen",
            "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
            ENV["QWEN_API_KEY"], "qwen-plus",
        ))

    if ENV.get("GEMINI_API_KEY"):
        print("→ Gemini")
        results.append(gemini_call(ENV["GEMINI_API_KEY"]))

    for r in results:
        path = OUT / f"{r['brand'].lower()}.json"
        path.write_text(json.dumps(r, indent=2))
        print(f"  saved {path} ({r['elapsed_s']}s, {r['status']})")

    summary = OUT / "ALL.md"
    md = ["# AI Council — Meta-Consultation\n",
          f"Asked at {time.strftime('%Y-%m-%d %H:%M:%S')}\n"]
    for r in results:
        md.append(f"\n---\n\n## {r['brand']} ({r['elapsed_s']}s)\n")
        md.append(r.get("text", "(no response)"))
    summary.write_text("\n".join(md))
    print(f"\nSummary: {summary}")


if __name__ == "__main__":
    main()
