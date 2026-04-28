"""License management — validates against Lemon Squeezy, caches locally.

Flow:
  1. User buys at the store, receives a license key by email.
  2. User pastes the key into Settings → License → Activate.
  3. We POST to https://api.lemonsqueezy.com/v1/licenses/validate.
  4. If LS returns valid + matches our STORE_ID, cache at
     ~/.aicouncil/license.json with the validated_at timestamp.
  5. `is_pro()` reads the cache. If validated_at is older than 7 days,
     the license is "stale" — features still work, but the user should
     re-validate. (Tolerant: works fully offline for up to 7 days.)

Setup before shipping:
  - Set AICOUNCIL_STORE_ID env var (or hardcode STORE_ID below) to the
    Lemon Squeezy store ID that issues your licenses. Without it any LS
    license from any store will validate.
  - Set DEV_BYPASS=true for development to treat all users as Pro.

Storage layout (~/.aicouncil/license.json, chmod 600):
  {
    "tier": "pro",
    "key": "AAAA-BBBB-CCCC-DDDD",
    "validated_at": 1735000000,
    "customer_email": "user@example.com",
    "instance_name": "AI Council on user's MacBook"
  }
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .config import CONFIG_DIR

LICENSE_PATH = CONFIG_DIR / "license.json"
LS_VALIDATE_URL = "https://api.lemonsqueezy.com/v1/licenses/validate"
LS_ACTIVATE_URL = "https://api.lemonsqueezy.com/v1/licenses/activate"
LS_DEACTIVATE_URL = "https://api.lemonsqueezy.com/v1/licenses/deactivate"

CACHE_TTL_DAYS = 7

# Set this to your Lemon Squeezy store ID after creating the storefront.
# Until then any LS-issued key for any store will activate Pro.
STORE_ID = os.environ.get("AICOUNCIL_STORE_ID", "")

# When true, every user is Pro. Useful for the developer's own dev environment.
DEV_BYPASS = os.environ.get("AICOUNCIL_LICENSE_BYPASS", "").lower() in (
    "1", "true", "yes",
)


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------
def _read() -> dict:
    if not LICENSE_PATH.exists():
        return {}
    try:
        return json.loads(LICENSE_PATH.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


def _write(info: dict) -> None:
    CONFIG_DIR.mkdir(mode=0o700, exist_ok=True)
    LICENSE_PATH.write_text(json.dumps(info, indent=2))
    try:
        os.chmod(LICENSE_PATH, 0o600)
    except OSError:
        pass


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) < 12:
        return "*" * len(key)
    return key[:4] + "..." + key[-4:]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def is_pro() -> bool:
    """True if the current install has an active Pro license (or dev bypass)."""
    if DEV_BYPASS:
        return True
    info = _read()
    if info.get("tier") != "pro":
        return False
    validated_at = info.get("validated_at", 0)
    age_days = (time.time() - validated_at) / 86400
    return age_days < CACHE_TTL_DAYS


def status() -> dict:
    """Detailed license state for display in Settings."""
    if DEV_BYPASS:
        return {
            "tier": "pro",
            "valid": True,
            "stale": False,
            "dev_bypass": True,
            "store_configured": bool(STORE_ID),
        }
    info = _read()
    if info.get("tier") != "pro":
        return {
            "tier": "free",
            "valid": True,
            "stale": False,
            "dev_bypass": False,
            "store_configured": bool(STORE_ID),
        }
    validated_at = info.get("validated_at", 0)
    age_days = (time.time() - validated_at) / 86400
    return {
        "tier": "pro",
        "valid": age_days < CACHE_TTL_DAYS,
        "stale": age_days >= CACHE_TTL_DAYS,
        "key_preview": _mask(info.get("key", "")),
        "customer_email": info.get("customer_email", ""),
        "instance_name": info.get("instance_name", ""),
        "validated_at": validated_at,
        "validated_age_days": round(age_days, 1),
        "dev_bypass": False,
        "store_configured": bool(STORE_ID),
    }


def activate(license_key: str, instance_name: str = "AI Council") -> dict:
    """Validate a key against Lemon Squeezy and persist on success.

    Returns {ok: bool, message: str, status: dict?}.
    """
    key = (license_key or "").strip()
    if not key:
        return {"ok": False, "message": "Empty license key."}

    body = urllib.parse.urlencode({
        "license_key": key,
        "instance_name": instance_name,
    }).encode()
    req = urllib.request.Request(
        LS_VALIDATE_URL,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            payload = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode()[:200]
        except Exception:
            pass
        return {"ok": False, "message": f"HTTP {e.code}: {body}"}
    except urllib.error.URLError as e:
        return {"ok": False,
                "message": f"Network error reaching Lemon Squeezy: {e.reason}"}
    except Exception as e:
        return {"ok": False, "message": f"{type(e).__name__}: {e}"}

    valid = payload.get("valid", False)
    if not valid:
        err = payload.get("error") or "License is invalid, expired, or refunded."
        return {"ok": False, "message": err}

    # Optional store-id check — without it, any LS license activates.
    if STORE_ID:
        meta = payload.get("meta") or {}
        store_id = meta.get("store_id")
        if str(store_id) != str(STORE_ID):
            return {"ok": False,
                    "message": (f"This license is for a different store "
                                f"(got store {store_id}, expected {STORE_ID}).")}

    customer = payload.get("customer") or {}
    meta = payload.get("meta") or {}
    info = {
        "tier": "pro",
        "key": key,
        "validated_at": int(time.time()),
        "customer_email": customer.get("email", ""),
        "instance_name": meta.get("name", instance_name),
        "store_id": (meta.get("store_id") or ""),
    }
    _write(info)
    return {"ok": True, "message": "Pro license activated.",
            "status": status()}


def deactivate() -> dict:
    """Remove the local license cache. Doesn't deactivate on Lemon Squeezy's
    side — the user can re-activate later with the same key."""
    if LICENSE_PATH.exists():
        try:
            LICENSE_PATH.unlink()
        except OSError as e:
            return {"ok": False, "message": str(e)}
    return {"ok": True, "message": "License removed locally.", "status": status()}
