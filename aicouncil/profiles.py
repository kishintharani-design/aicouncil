"""Brain Profiles — per-brain custom system prompts ('personas').

Lets the user say e.g. "ChatGPT plays optimist, Claude plays skeptic,
Gemini plays pragmatist" — and that one-liner is prepended to the system
prompt for that brain on every council call.

Stored in ~/.aicouncil/profiles.json.
"""

from __future__ import annotations

from pathlib import Path

from . import config


PROFILES_PATH = config.CONFIG_DIR / "profiles.json"


def get_all() -> dict[str, str]:
    return config._read_json(PROFILES_PATH, dict)


def get(brain_id: str) -> str:
    return get_all().get(brain_id, "")


def set_(brain_id: str, persona: str) -> dict[str, str]:
    profiles = get_all()
    if persona.strip():
        profiles[brain_id] = persona.strip()
    else:
        profiles.pop(brain_id, None)
    config._write_json(PROFILES_PATH, profiles)
    return profiles


def apply_to_system(brain_id: str, system: str) -> str:
    persona = get(brain_id)
    if not persona:
        return system
    line = f"PERSONA: {persona}"
    return f"{line}\n\n{system}".strip() if system else line


# Curated suggestions the UI offers as quick-picks
SUGGESTIONS = [
    "Optimist — argue for the upside, find the why-this-could-work angle",
    "Skeptic — find the strongest objection; assume something is wrong",
    "Pragmatist — focus on what can ship next week, ignore theory",
    "Academic — cite research, mention uncertainty, qualify claims",
    "Devil's advocate — argue the opposite of the obvious answer",
    "First-principles thinker — break to fundamentals, no analogies",
    "Storyteller — explain through narrative and examples, not bullets",
    "Adversarial reviewer — assume the answer is wrong; find the bug",
    "Quant — quantify everything; if you can't, say why you can't",
    "Senior IC — assume the user is technical; skip the basics",
]
