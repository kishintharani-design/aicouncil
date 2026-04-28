"""Local persistence at ~/.aicouncil/.

Three files:
  - keys.json         (chmod 600)  — API keys for the 6 fixed slots
  - custom_slots.json (chmod 600)  — up to 4 custom brain slots (label, url,
                                     endpoint_type, model, api_key)
  - prefs.json        (chmod 644)  — model overrides, selected brains, theme

We never bundle keys with the app. Users enter them in the Settings page;
the file lives on the user's machine and is not transmitted anywhere except
to the AI provider it belongs to.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

CONFIG_DIR = Path(os.path.expanduser("~/.aicouncil"))
KEYS_PATH = CONFIG_DIR / "keys.json"
CUSTOM_PATH = CONFIG_DIR / "custom_slots.json"
PREFS_PATH = CONFIG_DIR / "prefs.json"

DEFAULT_PREFS = {
    "models": {},
    "selected_brains": [],
    "default_mode": "ask",
    "theme": "dark",
    "debate_rounds": 2,
    "synth_brain": None,
}

MAX_CUSTOM_SLOTS = 4
SUPPORTED_ENDPOINT_TYPES = {"openai", "anthropic", "gemini"}


def _ensure_dir() -> None:
    CONFIG_DIR.mkdir(mode=0o700, exist_ok=True)
    try:
        os.chmod(CONFIG_DIR, 0o700)
    except OSError:
        pass


def _read_json(path: Path, default):
    if not path.exists():
        return default() if callable(default) else default
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return default() if callable(default) else default


def _write_json(path: Path, data, secret: bool = False) -> None:
    _ensure_dir()
    path.write_text(json.dumps(data, indent=2))
    try:
        os.chmod(path, 0o600 if secret else 0o644)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Fixed-slot keys
# ---------------------------------------------------------------------------
def get_keys() -> dict[str, str]:
    return _read_json(KEYS_PATH, dict)


def set_key(provider_id: str, key: str) -> None:
    keys = get_keys()
    if key.strip():
        keys[provider_id] = key.strip()
    else:
        keys.pop(provider_id, None)
    _write_json(KEYS_PATH, keys, secret=True)


# ---------------------------------------------------------------------------
# Custom slots
# ---------------------------------------------------------------------------
def get_custom_slots() -> list[dict]:
    return _read_json(CUSTOM_PATH, list)


def _validate_slot(slot: dict) -> tuple[bool, str]:
    if not slot.get("id"):
        return False, "Missing id"
    if not re.fullmatch(r"custom_[1-4]", slot["id"]):
        return False, "id must be custom_1..custom_4"
    if slot.get("endpoint_type") not in SUPPORTED_ENDPOINT_TYPES:
        return False, f"endpoint_type must be one of {SUPPORTED_ENDPOINT_TYPES}"
    if slot["endpoint_type"] in ("openai", "anthropic") and not slot.get("url"):
        return False, "URL required for this endpoint type"
    if not slot.get("model"):
        return False, "Model required"
    return True, ""


def upsert_custom_slot(slot: dict) -> dict:
    """slot keys: id, label, endpoint_type, url, model, api_key."""
    ok, msg = _validate_slot(slot)
    if not ok:
        raise ValueError(msg)
    slots = get_custom_slots()
    slots = [s for s in slots if s.get("id") != slot["id"]]
    if len(slots) >= MAX_CUSTOM_SLOTS:
        raise ValueError(f"Max {MAX_CUSTOM_SLOTS} custom slots")
    slots.append({
        "id": slot["id"],
        "label": slot.get("label") or slot["id"],
        "endpoint_type": slot["endpoint_type"],
        "url": slot.get("url", ""),
        "model": slot["model"],
        "api_key": slot.get("api_key", ""),
    })
    slots.sort(key=lambda s: s["id"])
    _write_json(CUSTOM_PATH, slots, secret=True)
    return slot


def delete_custom_slot(slot_id: str) -> None:
    slots = [s for s in get_custom_slots() if s.get("id") != slot_id]
    _write_json(CUSTOM_PATH, slots, secret=True)


def configured_brains() -> list[str]:
    """All brain IDs that have a usable key configured."""
    out = [pid for pid, k in get_keys().items() if k]
    for slot in get_custom_slots():
        if slot.get("api_key") and slot.get("model"):
            out.append(slot["id"])
    return out


# ---------------------------------------------------------------------------
# Preferences
# ---------------------------------------------------------------------------
def get_prefs() -> dict:
    prefs = _read_json(PREFS_PATH, lambda: dict(DEFAULT_PREFS))
    for k, v in DEFAULT_PREFS.items():
        prefs.setdefault(k, v)
    return prefs


def update_prefs(updates: dict) -> dict:
    prefs = get_prefs()
    prefs.update(updates)
    _write_json(PREFS_PATH, prefs)
    return prefs


# ---------------------------------------------------------------------------
# Public-safe view (never returns secrets)
# ---------------------------------------------------------------------------
def public_status() -> dict:
    keys = get_keys()
    slots = get_custom_slots()
    return {
        "fixed": {
            pid: {"configured": bool(k), "preview": _mask(k)}
            for pid, k in {**{p: "" for p in [
                "openai", "gemini", "perplexity", "deepseek", "qwen", "kimi",
            ]}, **keys}.items()
        },
        "custom_slots": [
            {
                "id": s["id"],
                "label": s.get("label"),
                "endpoint_type": s.get("endpoint_type"),
                "url": s.get("url", ""),
                "model": s.get("model", ""),
                "configured": bool(s.get("api_key")),
                "preview": _mask(s.get("api_key", "")),
            }
            for s in slots
        ],
        "max_custom_slots": MAX_CUSTOM_SLOTS,
    }


def _mask(s: str) -> str:
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return s[:4] + "..." + s[-4:]
