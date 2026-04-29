"""License management — validates against Gumroad, caches locally.

Flow:
  1. User buys at https://kishin1.gumroad.com/l/zqfoj, receives a license
     key by email automatically (Gumroad generates it on every sale).
  2. User pastes the key into Settings → License → Activate.
  3. We POST to https://api.gumroad.com/v2/licenses/verify with the
     product_permalink and license_key.
  4. If Gumroad returns success, cache at ~/.aicouncil/license.json with
     the validated_at timestamp.
  5. `is_pro()` reads the cache. If validated_at is older than 7 days,
     the license is "stale" — features still work, but the user should
     re-validate. (Tolerant: works fully offline for up to 7 days.)

Setup:
  - GUMROAD_PRODUCT_ID env var (or hardcode PRODUCT_ID below) is the
    permalink slug from your Gumroad product (e.g. "zqfoj" for
    https://kishin1.gumroad.com/l/zqfoj). Without it the verify call
    fails because Gumroad needs a product to scope the key.
  - Set AICOUNCIL_LICENSE_BYPASS=true for development to treat all users
    as Pro.

Storage layout (~/.aicouncil/license.json, chmod 600):
  {
    "tier": "pro",
    "key": "AAAA-BBBB-CCCC-DDDD",
    "validated_at": 1735000000,
    "customer_email": "user@example.com",
    "uses": 1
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
GUMROAD_VERIFY_URL = "https://api.gumroad.com/v2/licenses/verify"

CACHE_TTL_DAYS = 7

# The Gumroad product permalink (the slug after /l/ in the buy URL).
# For https://kishin1.gumroad.com/l/zqfoj the permalink is "zqfoj".
PRODUCT_ID = os.environ.get("GUMROAD_PRODUCT_ID", "zqfoj")

# Public buy URL shown in the app and emails.
BUY_URL = os.environ.get(
    "GUMROAD_BUY_URL", "https://kishin1.gumroad.com/l/zqfoj"
)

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
            "store_configured": bool(PRODUCT_ID),
            "buy_url": BUY_URL,
        }
    info = _read()
    if info.get("tier") != "pro":
        return {
            "tier": "free",
            "valid": True,
            "stale": False,
            "dev_bypass": False,
            "store_configured": bool(PRODUCT_ID),
            "buy_url": BUY_URL,
        }
    validated_at = info.get("validated_at", 0)
    age_days = (time.time() - validated_at) / 86400
    return {
        "tier": "pro",
        "valid": age_days < CACHE_TTL_DAYS,
        "stale": age_days >= CACHE_TTL_DAYS,
        "key_preview": _mask(info.get("key", "")),
        "customer_email": info.get("customer_email", ""),
        "uses": info.get("uses", 1),
        "validated_at": validated_at,
        "validated_age_days": round(age_days, 1),
        "dev_bypass": False,
        "store_configured": bool(PRODUCT_ID),
        "buy_url": BUY_URL,
    }


def activate(license_key: str, instance_name: str = "AI Council") -> dict:
    """Validate a key against Gumroad and persist on success.

    Gumroad's `/v2/licenses/verify` returns:
      {success: true, uses: 1, purchase: {email, refunded, ...}}
    or
      {success: false, message: "That license does not exist..."}

    Returns {ok: bool, message: str, status: dict?}.
    """
    key = (license_key or "").strip()
    if not key:
        return {"ok": False, "message": "Empty license key."}
    if not PRODUCT_ID:
        return {"ok": False,
                "message": "Server misconfigured — GUMROAD_PRODUCT_ID env var not set."}

    body = urllib.parse.urlencode({
        "product_id": PRODUCT_ID,
        "license_key": key,
        "increment_uses_count": "false",  # we just validate; don't burn a use
    }).encode()
    req = urllib.request.Request(
        GUMROAD_VERIFY_URL,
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
        # Gumroad returns 404 for invalid keys with a JSON body — read it.
        body = ""
        try:
            body = e.read().decode()
            err_payload = json.loads(body)
            if "message" in err_payload:
                return {"ok": False, "message": err_payload["message"]}
        except Exception:
            pass
        return {"ok": False, "message": f"HTTP {e.code}: {body[:200]}"}
    except urllib.error.URLError as e:
        return {"ok": False,
                "message": f"Network error reaching Gumroad: {e.reason}"}
    except Exception as e:
        return {"ok": False, "message": f"{type(e).__name__}: {e}"}

    if not payload.get("success", False):
        err = payload.get("message") or "License is invalid, expired, or refunded."
        return {"ok": False, "message": err}

    purchase = payload.get("purchase") or {}
    if purchase.get("refunded"):
        return {"ok": False,
                "message": "This license was refunded — no longer valid."}
    if purchase.get("disputed"):
        return {"ok": False,
                "message": "This license is disputed/charged back."}

    info = {
        "tier": "pro",
        "key": key,
        "validated_at": int(time.time()),
        "customer_email": purchase.get("email", ""),
        "uses": payload.get("uses", 1),
        "product_id": PRODUCT_ID,
    }
    _write(info)
    return {"ok": True, "message": "Pro license activated.",
            "status": status()}


def deactivate() -> dict:
    """Remove the local license cache. Doesn't deactivate on Gumroad's
    side — the user can re-activate later with the same key."""
    if LICENSE_PATH.exists():
        try:
            LICENSE_PATH.unlink()
        except OSError as e:
            return {"ok": False, "message": str(e)}
    return {"ok": True, "message": "License removed locally.", "status": status()}
