"""FastAPI server. Run with `python -m aicouncil`."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import attachments as att
from . import config, cost as cost_mod, db, games, license as license_mod, profiles, provider_info, roles, templates
from .modes import ATTACH_CTX, MODES, ROLE_CTX, list_modes
from .providers import (
    FIXED_PROVIDERS,
    list_endpoint_types,
    list_fixed,
    resolve_brain,
)

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"

app = FastAPI(title="AI Council", version="0.1.0")
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@app.get("/")
async def index():
    return FileResponse(str(STATIC / "index.html"))


@app.get("/settings")
async def settings_page():
    return FileResponse(str(STATIC / "settings.html"))


@app.get("/arena")
async def arena_page():
    return FileResponse(str(STATIC / "arena.html"))


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------
@app.get("/api/meta")
async def meta():
    status = config.public_status()
    prefs = config.get_prefs()
    fixed = list_fixed()
    # Enrich each fixed-provider record with descriptive metadata so the
    # Settings UI can show key-format hints, limits, gotchas inline.
    for p in fixed:
        info = provider_info.get_info(p["id"])
        if info:
            p["info"] = info
    return {
        "fixed_providers": fixed,
        "endpoint_types": list_endpoint_types(),
        "modes": list_modes(),
        "status": status,
        "prefs": prefs,
        "profiles": profiles.get_all(),
        "profile_suggestions": profiles.SUGGESTIONS,
        "templates": templates.list_templates(),
        "roles": roles.list_roles(),
        "user_roles": roles.get_user(),
        "stats": db.stats(),
        "max_total_brains": 10,
        "honesty_directive_default": provider_info.HONESTY_DIRECTIVE_DEFAULT,
        "honesty_directive_active": provider_info.get_honesty_directive(prefs),
        "license": license_mod.status(),
    }


# ---------------------------------------------------------------------------
# License (Lemon Squeezy)
# ---------------------------------------------------------------------------
@app.get("/api/license")
async def get_license():
    return license_mod.status()


class LicenseActivate(BaseModel):
    license_key: str
    instance_name: str = "AI Council"


@app.post("/api/license/activate")
async def post_license_activate(payload: LicenseActivate):
    return license_mod.activate(payload.license_key, payload.instance_name)


@app.delete("/api/license")
async def delete_license():
    return license_mod.deactivate()


# ---------------------------------------------------------------------------
# Keys (fixed slots)
# ---------------------------------------------------------------------------
class KeyUpdate(BaseModel):
    provider_id: str
    key: str = ""


class KeyTest(BaseModel):
    provider_id: str
    key: str | None = None     # optional — if missing, uses the saved key
    model: str | None = None   # optional override


@app.post("/api/test-connection")
async def test_connection(payload: KeyTest):
    """Live-ping a provider with the smallest possible request to verify the
    key works. Returns {ok, latency_ms, message} — message is the provider's
    own response on failure, so the user sees exactly what's wrong."""
    import time as _t
    if payload.provider_id in FIXED_PROVIDERS:
        prov = FIXED_PROVIDERS[payload.provider_id]
        key = payload.key or config.get_keys().get(payload.provider_id) or ""
        model = payload.model or config.get_prefs().get("models", {}).get(
            payload.provider_id) or prov.default_model
        # Honor region pref so the test hits the same endpoint as live calls.
        url = prov.url
        if prov.endpoints:
            region = (config.get_prefs().get("regions", {}) or {}).get(
                payload.provider_id) or prov.default_region
            url = prov.endpoints.get(region, prov.url)
        spec_kwargs = dict(
            id=prov.id, label=prov.label, endpoint_type=prov.endpoint_type,
            url=url, model=model, api_key=key, vision=prov.vision,
        )
    else:
        # custom slot
        slot = next((s for s in config.get_custom_slots()
                     if s["id"] == payload.provider_id), None)
        if not slot:
            raise HTTPException(404, "Unknown provider id")
        from .providers import BrainSpec
        spec_kwargs = dict(
            id=slot["id"], label=slot.get("label") or slot["id"],
            endpoint_type=slot["endpoint_type"], url=slot.get("url", ""),
            model=payload.model or slot.get("model", ""),
            api_key=payload.key or slot.get("api_key", ""),
            vision=bool(slot.get("vision")),
        )
    if not spec_kwargs["api_key"]:
        return {"ok": False, "message": "No API key configured.",
                "latency_ms": 0}

    from .providers import BrainSpec, stream_spec
    spec = BrainSpec(**spec_kwargs)
    msgs = [{"role": "user", "content": "Reply with just OK."}]
    started = _t.monotonic()
    try:
        chunks = []
        async for chunk in stream_spec(spec, msgs, temperature=0.0):
            chunks.append(chunk)
            if sum(len(c) for c in chunks) > 50:
                break  # we only need a few tokens to confirm it works
        elapsed_ms = int((_t.monotonic() - started) * 1000)
        sample = "".join(chunks).strip()[:80]
        return {"ok": True, "latency_ms": elapsed_ms,
                "message": f"Got: {sample!r}" if sample else "Connected (empty reply)."}
    except Exception as e:
        elapsed_ms = int((_t.monotonic() - started) * 1000)
        msg = str(e)[:300]
        hint = provider_info.diagnose_401(payload.provider_id,
                                          spec_kwargs["api_key"])
        if hint:
            msg = f"{msg}\n→ {hint}"
        return {"ok": False, "latency_ms": elapsed_ms, "message": msg}


@app.post("/api/keys")
async def update_key(payload: KeyUpdate):
    if payload.provider_id not in FIXED_PROVIDERS:
        raise HTTPException(400, f"Unknown fixed provider: {payload.provider_id}")
    # Validate the key format and warn (don't reject — user might have a
    # legitimate non-standard key, e.g. a re-keyed legacy account).
    warning = None
    if payload.key:
        warning = provider_info.diagnose_401(payload.provider_id, payload.key)
    config.set_key(payload.provider_id, payload.key)
    return {"ok": True, "status": config.public_status(), "warning": warning}


# ---------------------------------------------------------------------------
# Custom slots
# ---------------------------------------------------------------------------
class CustomSlotUpdate(BaseModel):
    id: str
    label: str = ""
    endpoint_type: str
    url: str = ""
    model: str
    api_key: str = ""


@app.post("/api/custom_slots")
async def upsert_custom_slot(payload: CustomSlotUpdate):
    try:
        config.upsert_custom_slot(payload.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "status": config.public_status()}


@app.delete("/api/custom_slots/{slot_id}")
async def delete_custom_slot(slot_id: str):
    config.delete_custom_slot(slot_id)
    return {"ok": True, "status": config.public_status()}


# ---------------------------------------------------------------------------
# Preferences
# ---------------------------------------------------------------------------
class PrefsUpdate(BaseModel):
    updates: dict


@app.post("/api/prefs")
async def update_prefs(payload: PrefsUpdate):
    return config.update_prefs(payload.updates)


# ---------------------------------------------------------------------------
# Brain Profiles (personas)
# ---------------------------------------------------------------------------
class ProfileUpdate(BaseModel):
    brain_id: str
    persona: str = ""


@app.post("/api/profiles")
async def update_profile(payload: ProfileUpdate):
    profiles.set_(payload.brain_id, payload.persona)
    return profiles.get_all()


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------
@app.get("/api/roles")
async def get_roles():
    return {"roles": roles.list_roles(), "user_roles": roles.get_user()}


class RoleSave(BaseModel):
    id: str
    label: str
    description: str = ""
    system_prompt: str


@app.post("/api/roles")
async def save_role(payload: RoleSave):
    if not license_mod.is_pro():
        raise HTTPException(402, "Custom roles are a Pro feature. "
                                  "Activate a license in Settings → License.")
    try:
        roles.save_user_role(payload.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "roles": roles.list_roles()}


@app.delete("/api/roles/{role_id}")
async def delete_role(role_id: str):
    try:
        roles.delete_user_role(role_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "roles": roles.list_roles()}


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------
@app.get("/api/templates")
async def get_templates():
    return {"templates": templates.list_templates(),
            "user_templates": templates.get_user()}


class TemplateSave(BaseModel):
    id: str
    label: str
    icon: str = ""
    mode: str = "ask"
    system: str = ""
    prompt_template: str
    fields: list = Field(default_factory=list)
    description: str = ""


@app.post("/api/templates")
async def save_template(payload: TemplateSave):
    if not license_mod.is_pro():
        raise HTTPException(402, "Custom templates are a Pro feature. "
                                  "Activate a license in Settings → License.")
    try:
        templates.save_user_template(payload.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.delete("/api/templates/{template_id}")
async def delete_template(template_id: str):
    templates.delete_user_template(template_id)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Sessions / history
# ---------------------------------------------------------------------------
@app.get("/api/sessions")
async def list_sessions(limit: int = 100, archived: bool = False):
    return {"sessions": db.list_sessions(limit=limit, archived=archived)}


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: int):
    s = db.get_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


class SessionUpdate(BaseModel):
    title: str | None = None
    starred: bool | None = None
    archived: bool | None = None


@app.post("/api/sessions/{session_id}")
async def update_session(session_id: int, payload: SessionUpdate):
    db.update_session(session_id, **payload.model_dump(exclude_unset=True))
    return {"ok": True}


@app.delete("/api/sessions/{session_id}")
async def delete_session_endpoint(session_id: int):
    db.delete_session(session_id)
    return {"ok": True}


@app.get("/api/search")
async def search(q: str = "", limit: int = 50):
    return {"hits": db.search(q, limit=limit)}


@app.get("/api/stats")
async def stats():
    return db.stats()


class TurnSave(BaseModel):
    session_id: int | None = None
    title: str | None = None
    mode: str
    prompt: str
    brain_ids: list[str]
    transcripts: dict[str, str]
    synth: str = ""
    tally: dict | None = None
    cost_cents: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    elapsed_ms: int = 0


@app.post("/api/turns")
async def save_turn(payload: TurnSave):
    sid = payload.session_id
    if not sid:
        sid = db.create_session(payload.title or payload.prompt[:60])
    turn_id = db.save_turn(
        sid, mode=payload.mode, prompt=payload.prompt,
        brain_ids=payload.brain_ids, transcripts=payload.transcripts,
        synth=payload.synth, tally=payload.tally,
        cost_cents=payload.cost_cents,
        tokens_in=payload.tokens_in, tokens_out=payload.tokens_out,
        elapsed_ms=payload.elapsed_ms,
    )
    return {"session_id": sid, "turn_id": turn_id}


# ---------------------------------------------------------------------------
# Council request (SSE streaming)
# ---------------------------------------------------------------------------
class HistoryMessage(BaseModel):
    role: str
    content: str


class AttachmentInput(BaseModel):
    kind: str = ""             # "image" | "document" (auto-detected if empty)
    name: str
    mime: str = ""
    data_b64: str


class CouncilRequest(BaseModel):
    mode: str
    prompt: str
    brains: list[str] = Field(default_factory=list)
    history: list[HistoryMessage] = Field(default_factory=list)
    rounds: int = 2
    synth_brain: str | None = None
    defender_id: str | None = None
    judge_id: str | None = None
    model_overrides: dict[str, str] = Field(default_factory=dict)
    role_assignments: dict[str, str] = Field(default_factory=dict)
    attachments: list[AttachmentInput] = Field(default_factory=list)
    skip_synthesis: bool = False


def _resolve_specs(brain_ids: list[str], model_overrides: dict[str, str]):
    keys = config.get_keys()
    custom = config.get_custom_slots()
    region_overrides = config.get_prefs().get("regions", {}) or {}
    specs = []
    missing = []
    for bid in brain_ids:
        spec = resolve_brain(bid, keys, custom, model_overrides,
                              region_overrides=region_overrides)
        if spec is None:
            missing.append(bid)
        else:
            specs.append(spec)
    return specs, missing


def _sse(event: dict) -> bytes:
    return f"data: {json.dumps(event)}\n\n".encode()


@app.post("/api/council")
async def council(req: CouncilRequest):
    if req.mode not in MODES:
        raise HTTPException(400, f"Unknown mode: {req.mode}")
    if not req.prompt.strip():
        raise HTTPException(400, "Empty prompt")
    specs, missing = _resolve_specs(req.brains, req.model_overrides)
    if not specs:
        raise HTTPException(400, "No usable brains selected (missing keys?)")

    mode_fn = MODES[req.mode]["fn"]
    history = [m.model_dump() for m in req.history]

    # Role assignments: union of saved defaults + per-request overrides
    default_roles = config.get_prefs().get("default_roles") or {}
    effective_roles = {**default_roles, **(req.role_assignments or {})}

    # Parse attachments now so we can fail fast with a useful error.
    parsed_attachments: list[att.Attachment] = []
    if req.attachments:
        try:
            parsed_attachments = att.parse_all(
                [a.model_dump() for a in req.attachments]
            )
        except ValueError as e:
            raise HTTPException(400, f"Attachment error: {e}")

    async def generator():
        yield _sse({
            "type": "start",
            "mode": req.mode,
            "brains": [{"id": s.id, "label": s.label, "model": s.model,
                        "role": effective_roles.get(s.id),
                        "vision": s.vision}
                       for s in specs],
            "missing": missing,
            "roles_active": effective_roles,
            "attachments": [
                {"kind": a.kind, "name": a.name, "mime": a.mime,
                 "bytes_size": a.bytes_size,
                 "doc_chars": len(a.text) if a.kind == "document" else 0}
                for a in parsed_attachments
            ],
        })
        role_token = ROLE_CTX.set(effective_roles)
        att_token = ATTACH_CTX.set(parsed_attachments or None)
        try:
            kwargs = {
                "prompt": req.prompt,
                "specs": specs,
                "history": history,
                "rounds": req.rounds,
                "synth_brain": req.synth_brain,
                "defender_id": req.defender_id,
                "judge_id": req.judge_id,
                "skip_synthesis": req.skip_synthesis,
            }
            async for ev in mode_fn(**kwargs):
                yield _sse(ev)
        except asyncio.CancelledError:
            yield _sse({"type": "cancelled"})
        except Exception as e:
            yield _sse({"type": "error", "brain_id": "server",
                        "message": f"{type(e).__name__}: {e}"})
        finally:
            ROLE_CTX.reset(role_token)
            ATTACH_CTX.reset(att_token)

    return StreamingResponse(generator(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no",
                                      "Connection": "keep-alive"})


# ---------------------------------------------------------------------------
# Markdown export
# ---------------------------------------------------------------------------
class ExportRequest(BaseModel):
    mode: str
    prompt: str
    brain_labels: dict[str, str]
    transcripts: dict[str, str]
    synth: str = ""
    tally: dict | None = None
    cost_cents: int = 0


@app.post("/api/export")
async def export_markdown(req: ExportRequest):
    lines = [
        f"# AI Council — {req.mode.replace('_', ' ').title()}",
        "",
        f"_{time.strftime('%Y-%m-%d %H:%M')}_",
        "",
        "## Question", "",
        req.prompt, "",
    ]
    for bid, text in req.transcripts.items():
        label = req.brain_labels.get(bid, bid)
        lines += [f"## {label}", "", text.strip(), ""]
    if req.synth:
        lines += ["## Synthesis", "", req.synth.strip(), ""]
    if req.tally:
        lines += ["## Tally", ""]
        for k, v in req.tally.items():
            lines.append(f"- **{k}**: {v}")
        lines.append("")
    if req.cost_cents:
        from .cost import fmt_usd
        lines += ["", f"_Cost: {fmt_usd(req.cost_cents)}_", ""]
    return JSONResponse({"markdown": "\n".join(lines)})


# ---------------------------------------------------------------------------
# Arena / games
# ---------------------------------------------------------------------------
@app.get("/api/arena/games")
async def arena_games():
    return {"games": games.list_games()}


class AdHocChallenge(BaseModel):
    prompt: str
    accepted_answers: list[str]
    game_type: str = "riddle"  # which scoring rules to apply
    difficulty: str = "medium"
    answer_format: str = ""


class ArenaPlayRequest(BaseModel):
    game_type: str
    difficulty: str = "medium"
    brains: list[str] = Field(default_factory=list)
    judge_id: str | None = None
    challenge_id: str | None = None
    # New: where to draw the challenge from
    source: str = "builtin"  # "builtin" | "user" | "mix"
    # New: ad-hoc one-shot custom challenge (overrides source if provided)
    ad_hoc: AdHocChallenge | None = None


class UserChallengeSave(BaseModel):
    game_type: str  # "riddle" | "trivia" | "speed_math"
    prompt: str
    accepted_answers: list[str]
    difficulty: str = "medium"
    answer_format: str = ""
    explanation: str = ""


def _arena_sse(event: dict) -> bytes:
    return f"data: {json.dumps(event)}\n\n".encode()


@app.post("/api/arena/play")
async def arena_play(req: ArenaPlayRequest):
    if not license_mod.is_pro():
        raise HTTPException(402, "Arena is a Pro feature. "
                                  "Activate a license in Settings → License.")
    if not req.brains:
        raise HTTPException(400, "Pick at least one brain.")

    # Build the challenge — three paths:
    #   1. ad-hoc: user provided prompt + answers in this request, one-shot
    #   2. user pool: pick from saved user challenges
    #   3. mix: random user-or-builtin
    #   4. builtin (default): curated/generated pool
    if req.ad_hoc:
        try:
            challenge = games.custom_challenge(
                prompt=req.ad_hoc.prompt,
                accepted_answers=req.ad_hoc.accepted_answers,
                game_type=req.ad_hoc.game_type,
                difficulty=req.ad_hoc.difficulty,
                answer_format=req.ad_hoc.answer_format,
            )
        except ValueError as e:
            raise HTTPException(400, str(e))
    else:
        if req.game_type not in games.GAMES:
            raise HTTPException(400, f"Unknown game: {req.game_type}")
        user_pool = []
        if req.source in ("user", "mix"):
            user_pool = db.list_user_challenges(game_type=req.game_type)
        try:
            challenge = games.new_challenge(
                req.game_type, req.difficulty,
                user_pool=user_pool, source=req.source,
            )
        except ValueError as e:
            raise HTTPException(400, str(e))
        # Bump the use counter so the user sees their challenges getting played
        if challenge.id.startswith("user_"):
            try:
                cid = int(challenge.id.split("_", 1)[1])
                db.increment_user_challenge_uses(cid)
            except (ValueError, IndexError):
                pass
    specs, missing = _resolve_specs(req.brains, {})
    if not specs:
        raise HTTPException(400, "No usable brains selected.")

    # Build the prompt sent to each brain — keep it compact, give a clear
    # output format so we can grade automatically.
    arena_system = (
        "You are competing in a head-to-head AI council game. Speed and "
        "accuracy both count. Be concise. Follow the answer format exactly."
    )
    user_prompt = f"{challenge.prompt}\n\n{challenge.answer_format}"

    async def gen():
        yield _arena_sse({
            "type": "challenge",
            "id": challenge.id,
            "game_type": challenge.game_type,
            "difficulty": challenge.difficulty,
            "prompt": challenge.prompt,
            "answer_format": challenge.answer_format,
            "brains": [{"id": s.id, "label": s.label, "model": s.model}
                       for s in specs],
            "missing": missing,
        })

        # Run each brain in parallel, capture answer + time
        from .modes import _drain
        capture: dict[str, str] = {}
        meta: dict[str, dict] = {}  # brain_id -> {elapsed_ms, cost_cents, ...}
        queue: asyncio.Queue = asyncio.Queue()
        msgs = [
            {"role": "system", "content": arena_system},
            {"role": "user", "content": user_prompt},
        ]
        workers = [
            asyncio.create_task(_drain(s, msgs, queue, capture=capture,
                                       temperature=0.3))
            for s in specs
        ]
        pending = len(workers)
        while pending > 0:
            ev = await queue.get()
            # Forward chunks so user sees streaming, plus done/error/cost
            if ev["type"] == "chunk":
                yield _arena_sse(ev)
            elif ev["type"] == "cost":
                meta.setdefault(ev["brain_id"], {})
                meta[ev["brain_id"]]["cost_cents"] = ev.get("cost_cents", 0)
                meta[ev["brain_id"]]["tokens_in"] = ev.get("tokens_in", 0)
                meta[ev["brain_id"]]["tokens_out"] = ev.get("tokens_out", 0)
                yield _arena_sse(ev)
            elif ev["type"] == "done":
                meta.setdefault(ev["brain_id"], {})
                meta[ev["brain_id"]]["elapsed_ms"] = ev.get("elapsed_ms", 0)
                yield _arena_sse(ev)
                pending -= 1
            elif ev["type"] == "error":
                yield _arena_sse(ev)
                pending -= 1
            elif ev["type"] == "cancelled":
                pending -= 1
        await asyncio.gather(*workers, return_exceptions=True)

        # Score and rank
        results = []
        for s in specs:
            ans = capture.get(s.id, "").strip()
            results.append({
                "brain_id": s.id, "label": s.label, "model": s.model,
                "answer": ans,
                "correct": games.is_correct(challenge, ans),
                "elapsed_ms": meta.get(s.id, {}).get("elapsed_ms", 0),
                "cost_cents": meta.get(s.id, {}).get("cost_cents", 0),
                "tokens_in": meta.get(s.id, {}).get("tokens_in", 0),
                "tokens_out": meta.get(s.id, {}).get("tokens_out", 0),
            })
        ranked = games.rank_round(results)

        for r in ranked:
            db.save_game_result(
                game_type=challenge.game_type,
                challenge_id=challenge.id,
                challenge_prompt=challenge.prompt,
                difficulty=challenge.difficulty,
                brain_id=r["brain_id"], brain_label=r["label"],
                brain_model=r["model"], answer=r["answer"],
                correct=bool(r["correct"]), score=r["score"],
                rank=r["rank"], elapsed_ms=r["elapsed_ms"],
                cost_cents=r["cost_cents"],
                tokens_in=r["tokens_in"], tokens_out=r["tokens_out"],
            )

        yield _arena_sse({
            "type": "round_complete",
            "expected": challenge.expected,
            "results": ranked,
        })
        yield _arena_sse({"type": "final"})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@app.get("/api/arena/leaderboard")
async def arena_leaderboard(game_type: str | None = None):
    return {"leaderboard": db.arena_leaderboard(game_type=game_type),
            "filtered_by": game_type}


# ---------------------------------------------------------------------------
# Arena: user-defined challenges (Pro)
# ---------------------------------------------------------------------------
@app.get("/api/arena/challenges")
async def list_arena_challenges(game_type: str | None = None):
    return {"challenges": db.list_user_challenges(game_type=game_type)}


@app.post("/api/arena/challenges")
async def save_arena_challenge(payload: UserChallengeSave):
    if not license_mod.is_pro():
        raise HTTPException(402, "Custom challenges are a Pro feature. "
                                  "Activate a license in Settings → License.")
    try:
        cid = db.save_user_challenge(
            game_type=payload.game_type,
            prompt=payload.prompt,
            accepted_answers=payload.accepted_answers,
            difficulty=payload.difficulty,
            answer_format=payload.answer_format,
            explanation=payload.explanation,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "id": cid,
            "challenges": db.list_user_challenges()}


@app.delete("/api/arena/challenges/{challenge_id}")
async def delete_arena_challenge(challenge_id: int):
    if not license_mod.is_pro():
        raise HTTPException(402, "Pro required to manage custom challenges.")
    db.delete_user_challenge(challenge_id)
    return {"ok": True, "challenges": db.list_user_challenges()}


@app.get("/api/arena/recent")
async def arena_recent(limit: int = 20):
    return {"recent": db.arena_recent(limit=limit)}


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
@app.get("/api/health")
async def health():
    return {"ok": True, "version": "0.1.0"}
